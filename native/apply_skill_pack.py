#!/usr/bin/env python3
"""Cross-platform 1-click & install-time customer skill pack applier.

Syncs curated, customer-safe skill packs offline from native/skills (or module-catalog/skills)
into all 3 local AI environments:
  1. OpenClaw workspace/skills (Telegram & Zalo assistant)
  2. ~/.codex/skills           (Codex CLI / Codex Desktop)
  3. ~/.agents/skills          (Antigravity IDE)

Strictly enforces internal_exclude so internal ALT / host-VPS admin skills are never exposed.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sys


SKIP_DIR_NAMES = {".git", ".hg", ".svn", "__pycache__", "node_modules", "venv", ".venv", ".tox", ".mypy_cache"}
SKIP_FILE_NAMES = {"auth.json", ".env", ".env.local"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".token", ".secret", ".sqlite", ".sqlite3"}


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def unique(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        val = str(item or "").strip()
        if val and val not in seen:
            seen.add(val)
            out.append(val)
    return out


def resolve_home(explicit_home: str | None) -> Path:
    if explicit_home:
        return Path(explicit_home).expanduser().resolve()
    return Path.home().resolve()


def resolve_emtroly_state_dir(home: Path, custom_home: bool) -> Path:
    if custom_home:
        return home / ".emtroly"
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app:
            return Path(local_app) / "EmTroLy"
        return home / "AppData" / "Local" / "EmTroLy"
    return home / ".local" / "share" / "installer_emtroly"


def resolve_openclaw_root(explicit_root: str | None, home: Path) -> Path | None:
    if explicit_root:
        cand = Path(os.path.expandvars(explicit_root)).expanduser().resolve()
        return cand
    env_root = os.environ.get("OPENCLAW_STATE_DIR") or os.environ.get("OPENCLAW_ROOT") or ""
    if env_root.strip():
        cand = Path(os.path.expandvars(env_root.strip())).expanduser().resolve()
        if (cand / "openclaw.json").is_file() or (cand / "workspace").is_dir():
            return cand
    candidates = [home / "openclaw", home / ".openclaw", home / ".openclaw-member-emtroly"]
    for cand in candidates:
        if (cand / "openclaw.json").is_file():
            return cand.resolve()
    for cand in sorted(home.glob(".openclaw-member-*")):
        if (cand / "openclaw.json").is_file():
            return cand.resolve()
    return None


def resolve_catalog_file(explicit_catalog: str | None, openclaw_root: Path | None) -> Path:
    script_dir = Path(__file__).resolve().parent
    repo_root = script_dir.parent
    candidates: list[Path] = []
    if explicit_catalog:
        candidates.append(Path(os.path.expandvars(explicit_catalog)).expanduser())
    candidates.extend([
        repo_root / "profiles" / "customer-skill-packs.json",
        script_dir / "profiles" / "customer-skill-packs.json",
        script_dir / "customer-skill-packs.json",
    ])
    if openclaw_root:
        candidates.extend([
            openclaw_root / "module-catalog" / "profiles" / "customer-skill-packs.json",
            openclaw_root / "profiles" / "customer-skill-packs.json",
        ])
    for cand in candidates:
        if cand.is_file():
            return cand.resolve()
    raise SystemExit("Customer skill packs catalog not found (customer-skill-packs.json)")


def resolve_skills_source(explicit_source: str | None, openclaw_root: Path | None) -> Path:
    script_dir = Path(__file__).resolve().parent
    repo_root = script_dir.parent
    candidates: list[Path] = []
    if explicit_source:
        candidates.append(Path(os.path.expandvars(explicit_source)).expanduser())
    candidates.extend([
        script_dir / "skills",
        repo_root / "native" / "skills",
        repo_root / "module-catalog" / "skills",
    ])
    if openclaw_root:
        candidates.append(openclaw_root / "module-catalog" / "skills")
    for cand in candidates:
        if cand.is_dir():
            return cand.resolve()
    raise SystemExit("Bundled skills source directory not found")


class SkillPackCatalog:
    def __init__(self, catalog_path: Path):
        self.path = catalog_path
        data = read_json(catalog_path)
        self.default_install_pack = str(data.get("default_install_pack") or "customer-essential")
        self.default_zalo_pack = str(data.get("default_zalo_pack") or "skill-pack-zalo")
        self.internal_exclude = set(unique(list(data.get("internal_exclude") or [])))
        self.packs: dict[str, dict] = {}
        for item in data.get("packs") or []:
            pid = str(item.get("id") or "").strip()
            if pid:
                self.packs[pid] = dict(item)

    def get_pack(self, pack_id: str) -> dict:
        if pack_id not in self.packs:
            raise SystemExit(f"Unknown customer skill pack: {pack_id}")
        return self.packs[pack_id]

    def expand_pack_ids(self, pack_ids: list[str]) -> list[str]:
        expanded: list[str] = []

        def _visit(pid: str, stack: set[str]) -> None:
            if pid in stack:
                raise SystemExit(f"Skill pack cycle detected: {pid}")
            pack = self.get_pack(pid)
            for child in pack.get("includes_packs") or []:
                _visit(str(child).strip(), stack | {pid})
            if pid not in expanded:
                expanded.append(pid)

        for root_id in unique(pack_ids):
            _visit(root_id, set())
        return expanded

    def resolve_skills(self, pack_ids: list[str]) -> list[str]:
        all_packs = self.expand_pack_ids(pack_ids)
        skills: list[str] = []
        for pid in all_packs:
            pack = self.get_pack(pid)
            for sk in pack.get("skills") or []:
                s_name = str(sk).strip()
                if not s_name:
                    continue
                if s_name in self.internal_exclude:
                    raise SystemExit(f"Security violation: pack '{pid}' references excluded internal skill '{s_name}'")
                if s_name not in skills:
                    skills.append(s_name)
        return skills

    def validate_source(self, skills: list[str], source_dir: Path) -> None:
        missing = [sk for sk in skills if not (source_dir / sk / "SKILL.md").is_file()]
        if missing:
            raise SystemExit("Missing skill payloads in source: " + ", ".join(missing))


def _ignore_copy(_dir: str, names: list[str]) -> set[str]:
    ignored: set[str] = set()
    base = Path(_dir)
    for name in names:
        cand = base / name
        low = name.lower()
        if (
            name in SKIP_DIR_NAMES
            or low in SKIP_FILE_NAMES
            or ".bak-" in low
            or Path(low).suffix in SKIP_SUFFIXES
            or cand.is_symlink()
        ):
            ignored.add(name)
    return ignored


def copy_skill_clean(src: Path, dest: Path) -> bool:
    src_real = src.resolve()
    if dest.exists():
        try:
            if dest.resolve() == src_real:
                return False
        except OSError:
            pass
        if dest.is_symlink() or dest.is_file():
            dest.unlink()
        else:
            shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src_real, dest, ignore=_ignore_copy, symlinks=False)
    return True


def is_pack_installed(
    catalog: SkillPackCatalog,
    pack_id: str,
    openclaw_root: Path | None,
    home: Path,
    state_dir: Path,
) -> bool:
    skills = catalog.resolve_skills([pack_id])
    if not skills:
        return False
    if openclaw_root and (openclaw_root / "openclaw.json").is_file():
        ws_skills = openclaw_root / "workspace" / "skills"
        return all((ws_skills / sk / "SKILL.md").is_file() for sk in skills)
    receipt = state_dir / "skill-packs" / f"{pack_id}.json"
    if not receipt.is_file():
        return False
    codex_dir = home / ".codex" / "skills"
    agents_dir = home / ".agents" / "skills"
    return all(
        (codex_dir / sk / "SKILL.md").is_file() or (agents_dir / sk / "SKILL.md").is_file()
        for sk in skills
    )


def discover_previously_enabled_packs(state_dir: Path, catalog: SkillPackCatalog) -> list[str]:
    pack_dir = state_dir / "skill-packs"
    if not pack_dir.is_dir():
        return []
    found: list[str] = []
    for item in sorted(pack_dir.glob("*.json")):
        pid = item.stem
        if pid in catalog.packs:
            found.append(pid)
    return found


def cmd_apply(args: argparse.Namespace) -> int:
    custom_home = bool(args.home)
    home = resolve_home(args.home)
    state_dir = resolve_emtroly_state_dir(home, custom_home)
    oc_root = resolve_openclaw_root(args.openclaw_root, home)
    catalog_path = resolve_catalog_file(args.catalog_file, oc_root)
    catalog = SkillPackCatalog(catalog_path)
    source_dir = resolve_skills_source(args.skills_source, oc_root)

    requested = list(args.pack or [])
    if not requested:
        requested = [catalog.default_install_pack]
    if args.include_zalo and catalog.default_zalo_pack not in requested:
        requested.append(catalog.default_zalo_pack)
    if args.sync_installed_packs:
        for prev_id in discover_previously_enabled_packs(state_dir, catalog):
            if prev_id not in requested:
                requested.append(prev_id)

    expanded_packs = catalog.expand_pack_ids(requested)
    skills = catalog.resolve_skills(requested)
    catalog.validate_source(skills, source_dir)

    targets: list[tuple[str, Path]] = []
    if oc_root and ((oc_root / "openclaw.json").is_file() or (oc_root / "workspace").is_dir() or args.openclaw_root):
        targets.append(("openclaw", oc_root / "workspace" / "skills"))
    allow_global = not args.skip_global_agents
    if allow_global and args.auto_global_if_under_home and oc_root is not None:
        try:
            oc_root.resolve().relative_to(home.resolve())
        except ValueError:
            allow_global = False
    if allow_global:
        targets.append(("codex", home / ".codex" / "skills"))
        targets.append(("antigravity", home / ".agents" / "skills"))

    if not targets:
        raise SystemExit("No target skill directories resolved")

    if args.dry_run:
        payload = {
            "ok": True,
            "dry_run": True,
            "packs": expanded_packs,
            "skill_count": len(skills),
            "skills": skills,
            "targets": {k: str(v) for k, v in targets},
        }
        if args.json:
            print(json.dumps(payload, ensure_ascii=False))
        else:
            print(f"dry_run_ok packs={','.join(expanded_packs)} skills={len(skills)}")
        return 0

    synced_targets: dict[str, str] = {}
    for label, target_root in targets:
        target_root.mkdir(parents=True, exist_ok=True)
        for sk in skills:
            copy_skill_clean(source_dir / sk, target_root / sk)
        synced_targets[label] = str(target_root)

    now_iso = datetime.now(timezone.utc).isoformat()
    for pid in expanded_packs:
        pack_meta = catalog.get_pack(pid)
        pack_skills = catalog.resolve_skills([pid])
        receipt_data = {
            "id": pid,
            "name": pack_meta.get("name", pid),
            "tier": pack_meta.get("tier", "optional"),
            "status": "installed",
            "installed_at": now_iso,
            "platform": sys.platform,
            "skill_count": len(pack_skills),
            "skills": pack_skills,
            "targets": synced_targets,
        }
        if allow_global or not oc_root:
            write_json(state_dir / "skill-packs" / f"{pid}.json", receipt_data)
        if oc_root and ((oc_root / "openclaw.json").is_file() or args.openclaw_root):
            write_json(oc_root / "module-state" / f"{pid}.json", receipt_data)

    result = {
        "ok": True,
        "packs": expanded_packs,
        "skill_count": len(skills),
        "skills": skills,
        "targets": synced_targets,
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(f"applied_packs={','.join(expanded_packs)} skills={len(skills)} targets={','.join(synced_targets.keys())}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    custom_home = bool(args.home)
    home = resolve_home(args.home)
    state_dir = resolve_emtroly_state_dir(home, custom_home)
    oc_root = resolve_openclaw_root(args.openclaw_root, home)
    catalog_path = resolve_catalog_file(args.catalog_file, oc_root)
    catalog = SkillPackCatalog(catalog_path)

    pack_ids = list(args.pack or list(catalog.packs.keys()))
    items = []
    for pid in pack_ids:
        meta = catalog.get_pack(pid)
        sk_list = catalog.resolve_skills([pid])
        inst = is_pack_installed(catalog, pid, oc_root, home, state_dir)
        items.append({
            "id": pid,
            "name": meta.get("name", pid),
            "tier": meta.get("tier", "optional"),
            "description": meta.get("description", ""),
            "installed": inst,
            "skill_count": len(sk_list),
            "skills": sk_list,
        })
    if args.json:
        print(json.dumps({"ok": True, "openclaw_root": str(oc_root) if oc_root else "", "packs": items}, ensure_ascii=False))
    else:
        for it in items:
            state_lbl = "installed" if it["installed"] else "not-installed"
            print(f"{it['id']}\t{state_lbl}\t{it['skill_count']}")
    return 0


def cmd_prune_bundle(args: argparse.Namespace) -> int:
    bundle_dir = Path(args.bundle_skills_dir).expanduser().resolve()
    if not bundle_dir.is_dir():
        raise SystemExit(f"Bundle skills directory not found: {bundle_dir}")
    catalog_path = resolve_catalog_file(args.catalog_file, None)
    catalog = SkillPackCatalog(catalog_path)

    protected: set[str] = set()
    for pid in catalog.packs:
        protected.update(catalog.resolve_skills([pid]))
    if args.module_skills_file:
        mod_map_path = Path(args.module_skills_file).expanduser().resolve()
        if mod_map_path.is_file():
            mod_map = read_json(mod_map_path)
            for mod_skills in mod_map.values():
                if isinstance(mod_skills, list):
                    protected.update(str(s).strip() for s in mod_skills if s)

    removed: list[str] = []
    for child in sorted(bundle_dir.iterdir()):
        if not child.is_dir():
            continue
        if child.name in catalog.internal_exclude and child.name not in protected:
            shutil.rmtree(child)
            removed.append(child.name)
    print(f"pruned_internal_skills={len(removed)}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply customer skill packs across OpenClaw, Codex CLI, and Antigravity IDE.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_apply = sub.add_parser("apply")
    p_apply.add_argument("--pack", action="append", default=[])
    p_apply.add_argument("--include-zalo", action="store_true")
    p_apply.add_argument("--sync-installed-packs", action="store_true")
    p_apply.add_argument("--openclaw-root", default="")
    p_apply.add_argument("--home", default="")
    p_apply.add_argument("--catalog-file", default="")
    p_apply.add_argument("--skills-source", default="")
    p_apply.add_argument("--skip-global-agents", action="store_true")
    p_apply.add_argument("--auto-global-if-under-home", action="store_true")
    p_apply.add_argument("--dry-run", action="store_true")
    p_apply.add_argument("--json", action="store_true")

    p_status = sub.add_parser("status")
    p_status.add_argument("--pack", action="append", default=[])
    p_status.add_argument("--openclaw-root", default="")
    p_status.add_argument("--home", default="")
    p_status.add_argument("--catalog-file", default="")
    p_status.add_argument("--json", action="store_true")

    p_prune = sub.add_parser("prune-bundle")
    p_prune.add_argument("--bundle-skills-dir", required=True)
    p_prune.add_argument("--catalog-file", default="")
    p_prune.add_argument("--module-skills-file", default="")

    args = parser.parse_args()
    if args.command == "apply":
        return cmd_apply(args)
    if args.command == "status":
        return cmd_status(args)
    return cmd_prune_bundle(args)


if __name__ == "__main__":
    raise SystemExit(main())
