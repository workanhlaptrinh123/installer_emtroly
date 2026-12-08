#!/usr/bin/env python3
"""Cross-platform customer skill pack applier & live GitHub skill synchronizer.

Supports both:
  - Instant offline application from bundled native/skills (or module-catalog/skills)
  - Live 1-click & Telegram/install-time updates from https://github.com/nhuanlaptrinh/skills
    via codeload ZIP (no git required, no GitHub API rate limit, automatic fallback to offline bundle)

Syncs clean customer skills into all 3 local AI environments:
  1. OpenClaw workspace/skills (Telegram & Zalo assistant)
  2. ~/.codex/skills           (Codex CLI / Codex Desktop)
  3. ~/.agents/skills          (Antigravity IDE)

Strictly enforces internal_exclude + internal prefix guards so internal ALT / VPS skills are never exposed.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any
import urllib.error
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass


DEFAULT_GITHUB_REPO = "nhuanlaptrinh/skills"
DEFAULT_GITHUB_BRANCH = "main"
DEFAULT_GITHUB_ZIP_URL = f"https://codeload.github.com/{DEFAULT_GITHUB_REPO}/zip/refs/heads/{DEFAULT_GITHUB_BRANCH}"
TRUSTED_GITHUB_ZIP_RE = re.compile(
    r"^https://(?:codeload\.)?github\.com/nhuanlaptrinh/skills/(?:zip/refs/heads/|archive/refs/heads/)[A-Za-z0-9._/-]+$"
)

SKIP_DIR_NAMES = {".git", ".hg", ".svn", "__pycache__", "node_modules", "venv", ".venv", ".tox", ".mypy_cache"}
SKIP_FILE_NAMES = {"auth.json", ".env", ".env.local"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".token", ".secret", ".sqlite", ".sqlite3", ".db"}

INTERNAL_SKILL_PREFIXES = (
    "partner-token-",
    "cdx-reseller-",
    "member-vps-",
    "finance-nhuan-",
    "quan-ly-tai-khoan-",
    "quan-ly-cong-viec-team-alt",
    "quan-ly-vps-",
    "meta-ads-",
    "citizen-registry-",
)

# Core runtime/onboarding skills tightly coupled to the bundled OpenClaw version
# (e.g. deploy-native.py core version gate, Zalo typing/reply patches, owner setup).
# Live GitHub skill sync must never overwrite or downgrade these from the external repo.
INSTALLER_PINNED_RUNTIME_SKILLS = frozenset({
    "telegram-zalo-owner-login",
    "openclaw-zalouser-typing-fix",
    "openclaw-zalo-reply-mention",
    "openclaw-zalo-text-delivery-guard",
    "openclaw-zalo-reliability",
    "openclaw-zalo-qr-login",
    "openclaw-telegram-zalo-qr-delivery",
    "cap-full-quyen-telegram-openclaw",
    "cap-full-quyen-owner-telegram-zalo-openclaw",
    "sync-openclaw-owner-training",
    "tao-tro-ly-openclaw-windows-macos-linux",
})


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


def is_safe_skill_slug(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", name or ""))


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
        return Path(os.path.expandvars(explicit_root)).expanduser().resolve()
    env_root = os.environ.get("OPENCLAW_STATE_DIR") or os.environ.get("OPENCLAW_ROOT") or ""
    if env_root.strip():
        cand = Path(os.path.expandvars(env_root.strip())).expanduser().resolve()
        if (cand / "openclaw.json").is_file() or (cand / "workspace").is_dir():
            return cand
    for cand in (home / "openclaw", home / ".openclaw", home / ".openclaw-member-emtroly"):
        if (cand / "openclaw.json").is_file():
            return cand.resolve()
    for cand in sorted(home.glob(".openclaw-member-*")):
        if (cand / "openclaw.json").is_file():
            return cand.resolve()
    return None


def resolve_catalog_file(explicit_catalog: str | None, openclaw_root: Path | None, state_dir: Path | None = None) -> Path:
    script_dir = Path(__file__).resolve().parent
    repo_root = script_dir.parent
    candidates: list[Path] = []
    if explicit_catalog:
        candidates.append(Path(os.path.expandvars(explicit_catalog)).expanduser())
    if state_dir:
        candidates.append(state_dir / "github-skills-cache" / "customer-skill-packs.json")
    if openclaw_root:
        candidates.extend([
            openclaw_root / "module-catalog" / "profiles" / "customer-skill-packs.json",
            openclaw_root / "profiles" / "customer-skill-packs.json",
        ])
    candidates.extend([
        repo_root / "profiles" / "customer-skill-packs.json",
        script_dir / "profiles" / "customer-skill-packs.json",
        script_dir / "customer-skill-packs.json",
    ])
    for cand in candidates:
        if cand.is_file():
            return cand.resolve()
    raise SystemExit("Customer skill packs catalog not found (customer-skill-packs.json)")


def resolve_skills_sources(
    explicit_source: str | None,
    openclaw_root: Path | None,
    state_dir: Path | None = None,
) -> list[Path]:
    """Return ordered skill source directories (live GitHub cache first, bundled fallback second)."""
    script_dir = Path(__file__).resolve().parent
    repo_root = script_dir.parent
    candidates: list[Path] = []
    if explicit_source:
        candidates.append(Path(os.path.expandvars(explicit_source)).expanduser())
    if state_dir:
        candidates.append(state_dir / "github-skills-cache" / "skills")
    if openclaw_root:
        candidates.append(openclaw_root / "module-catalog" / "skills")
    candidates.extend([
        script_dir / "skills",
        repo_root / "native" / "skills",
        repo_root / "module-catalog" / "skills",
    ])
    out: list[Path] = []
    seen: set[Path] = set()
    for cand in candidates:
        if cand.is_dir():
            real = cand.resolve()
            if real not in seen:
                seen.add(real)
                out.append(real)
    if not out:
        raise SystemExit("Bundled skills source directory not found")
    return out


def locate_skill_in_sources(skill_name: str, sources: list[Path]) -> Path | None:
    for src_root in sources:
        cand = src_root / skill_name
        if (cand / "SKILL.md").is_file():
            return cand
    return None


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

    def is_excluded(self, skill_name: str) -> bool:
        s = str(skill_name or "").strip()
        if not s or not is_safe_skill_slug(s):
            return True
        if s in self.internal_exclude:
            return True
        low = s.lower()
        return any(low.startswith(pref) for pref in INTERNAL_SKILL_PREFIXES)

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

    def discover_extra_customer_skills(self, sources: list[Path]) -> list[str]:
        """Auto-discover any newly added customer-safe skills (e.g. pushed to nhuanlaptrinh/skills)."""
        known_in_packs: set[str] = set()
        for pid in self.packs:
            for sk in self.packs[pid].get("skills") or []:
                known_in_packs.add(str(sk).strip())
        extras: list[str] = []
        seen: set[str] = set()
        for src_root in sources:
            if not src_root.is_dir():
                continue
            for child in sorted(src_root.iterdir()):
                if not child.is_dir() or child.name.startswith("."):
                    continue
                if not (child / "SKILL.md").is_file():
                    continue
                if self.is_excluded(child.name):
                    continue
                if child.name not in known_in_packs and child.name not in seen:
                    seen.add(child.name)
                    extras.append(child.name)
        return extras

    def resolve_skills(self, pack_ids: list[str], sources: list[Path] | None = None) -> list[str]:
        all_packs = self.expand_pack_ids(pack_ids)
        skills: list[str] = []
        for pid in all_packs:
            pack = self.get_pack(pid)
            for sk in pack.get("skills") or []:
                s_name = str(sk).strip()
                if not s_name:
                    continue
                if self.is_excluded(s_name):
                    raise SystemExit(f"Security violation: pack '{pid}' references excluded internal skill '{s_name}'")
                if s_name not in skills:
                    skills.append(s_name)
        if "skill-pack-all-customer" in all_packs and sources:
            for extra_sk in self.discover_extra_customer_skills(sources):
                if extra_sk not in skills:
                    skills.append(extra_sk)
        return skills

    def validate_sources(self, skills: list[str], sources: list[Path]) -> None:
        missing = [sk for sk in skills if locate_skill_in_sources(sk, sources) is None]
        if missing:
            raise SystemExit("Missing skill payloads in sources: " + ", ".join(missing))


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


def is_temp_path(target: Path) -> bool:
    try:
        tmp_base = Path(tempfile.gettempdir()).resolve()
        target.resolve().relative_to(tmp_base)
        return True
    except (ValueError, OSError):
        return False


def is_real_home_install(oc_root: Path, home: Path) -> bool:
    if is_temp_path(oc_root) and not is_temp_path(home):
        return False
    try:
        oc_root.resolve().relative_to(home.resolve())
        return True
    except (ValueError, OSError):
        return False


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
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src_real, dest, ignore=_ignore_copy, symlinks=False, dirs_exist_ok=True)
    return True


def is_pack_installed(
    catalog: SkillPackCatalog,
    pack_id: str,
    openclaw_root: Path | None,
    home: Path,
    state_dir: Path,
    sources: list[Path] | None = None,
) -> bool:
    skills = catalog.resolve_skills([pack_id], sources=sources)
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


def discover_previously_enabled_packs(state_dir: Path, oc_root: Path | None, catalog: SkillPackCatalog) -> list[str]:
    found: list[str] = []
    for folder in (
        state_dir / "skill-packs",
        (oc_root / "module-state") if oc_root else None,
    ):
        if folder and folder.is_dir():
            for item in sorted(folder.glob("*.json")):
                pid = item.stem
                if pid in catalog.packs and pid not in found:
                    found.append(pid)
    return found


def safe_extract_skills_zip(zip_path: Path, extract_dir: Path) -> Path:
    if not zipfile.is_zipfile(zip_path):
        raise RuntimeError("Downloaded archive is not a valid ZIP file")
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            raw_name = info.filename.replace("\\", "/")
            if not raw_name or raw_name.endswith("/"):
                continue
            rel = PurePosixPath(raw_name)
            if rel.is_absolute() or ".." in rel.parts:
                raise RuntimeError(f"Unsafe path in ZIP archive: {raw_name}")
            is_symlink = ((info.external_attr >> 16) & 0o170000) == 0o120000
            if is_symlink:
                continue
            if any(part in SKIP_DIR_NAMES for part in rel.parts[:-1]):
                continue
            fname_low = rel.name.lower()
            if fname_low in SKIP_FILE_NAMES or ".bak-" in fname_low or Path(fname_low).suffix in SKIP_SUFFIXES:
                continue
            dest_file = extract_dir.joinpath(*rel.parts)
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src_fp, open(dest_file, "wb") as dst_fp:
                shutil.copyfileobj(src_fp, dst_fp)
    top_entries = [c for c in extract_dir.iterdir()]
    if len(top_entries) == 1 and top_entries[0].is_dir():
        return top_entries[0]
    return extract_dir


def discover_extracted_repo_skills(repo_root: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    search_roots = [repo_root]
    if (repo_root / "skills").is_dir() and not (repo_root / "skills" / "SKILL.md").is_file():
        search_roots.append(repo_root / "skills")
    if (repo_root / ".system").is_dir():
        search_roots.append(repo_root / ".system")
    for s_root in search_roots:
        for child in sorted(s_root.iterdir()):
            if not child.is_dir() or child.name.startswith("."):
                continue
            if (child / "SKILL.md").is_file() and is_safe_skill_slug(child.name) and child.name not in found:
                found[child.name] = child
    return found


def pull_github_skills_into_cache(
    catalog_path: Path,
    state_dir: Path,
    oc_root: Path | None,
    zip_url: str = DEFAULT_GITHUB_ZIP_URL,
    local_zip_file: str = "",
    timeout_sec: int = 25,
) -> dict:
    env_test_zip = os.environ.get("EMTROLY_TEST_SKILLS_ZIP", "").strip()
    effective_zip_file = local_zip_file.strip() or env_test_zip

    td_kwargs = {"prefix": "emtroly-gh-skills-"}
    if sys.version_info >= (3, 12):
        td_kwargs["ignore_cleanup_errors"] = True
    with tempfile.TemporaryDirectory(**td_kwargs) as tmp_str:
        tmp_dir = Path(tmp_str)
        archive_path = tmp_dir / "skills.zip"
        if effective_zip_file:
            src_zip = Path(effective_zip_file).expanduser().resolve()
            if not src_zip.is_file():
                raise RuntimeError(f"Local test ZIP file not found: {src_zip}")
            shutil.copy2(src_zip, archive_path)
            source_label = f"file:{src_zip.name}"
        else:
            if not TRUSTED_GITHUB_ZIP_RE.fullmatch(zip_url):
                raise RuntimeError(f"Untrusted GitHub skills URL blocked: {zip_url}")
            req = urllib.request.Request(
                zip_url,
                headers={"User-Agent": "EmTroLy-SkillSync/1.0", "Accept": "application/zip"},
            )
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp, open(archive_path, "wb") as out_fp:
                shutil.copyfileobj(resp, out_fp)
            source_label = zip_url

        extracted_root = safe_extract_skills_zip(archive_path, tmp_dir / "extracted")

        # Optional remote manifest override inside nhuanlaptrinh/skills
        remote_catalog_cand = None
        for rel_cand in ("customer-skill-packs.json", "profiles/customer-skill-packs.json"):
            cand_file = extracted_root / rel_cand
            if cand_file.is_file():
                try:
                    probe = read_json(cand_file)
                    if isinstance(probe.get("packs"), list) and isinstance(probe.get("internal_exclude"), list):
                        remote_catalog_cand = cand_file
                        break
                except Exception:
                    pass

        cache_root = state_dir / "github-skills-cache"
        cache_skills_dir = cache_root / "skills"
        cache_skills_dir.mkdir(parents=True, exist_ok=True)

        active_catalog_path = catalog_path
        if remote_catalog_cand is not None:
            dest_cat = cache_root / "customer-skill-packs.json"
            shutil.copy2(remote_catalog_cand, dest_cat)
            if oc_root and (oc_root / "module-catalog" / "profiles").is_dir():
                shutil.copy2(remote_catalog_cand, oc_root / "module-catalog" / "profiles" / "customer-skill-packs.json")
            active_catalog_path = dest_cat

        catalog = SkillPackCatalog(active_catalog_path)

        # Optional customer-exclude.txt in nhuanlaptrinh/skills for quick 1-line exclusions
        extra_exclude_txt = extracted_root / "customer-exclude.txt"
        if extra_exclude_txt.is_file():
            for raw_line in extra_exclude_txt.read_text(encoding="utf-8-sig", errors="replace").splitlines():
                tok = raw_line.split("#", 1)[0].strip()
                if tok:
                    catalog.internal_exclude.add(tok)

        known_pack_skills: set[str] = set()
        for pid in catalog.packs:
            for sk in catalog.packs[pid].get("skills") or []:
                known_pack_skills.add(str(sk).strip())

        repo_skills = discover_extracted_repo_skills(extracted_root)
        if not repo_skills:
            raise RuntimeError("No valid skills found in GitHub archive")

        accepted: list[str] = []
        new_discovered: list[str] = []
        skipped_internal = 0
        oc_catalog_skills = (oc_root / "module-catalog" / "skills") if (oc_root and (oc_root / "openclaw.json").is_file()) else None
        if oc_catalog_skills:
            oc_catalog_skills.mkdir(parents=True, exist_ok=True)

        for pinned in INSTALLER_PINNED_RUNTIME_SKILLS:
            stale_cache = cache_skills_dir / pinned
            if stale_cache.exists():
                shutil.rmtree(stale_cache, ignore_errors=True)

        for sk_name, sk_dir in repo_skills.items():
            if catalog.is_excluded(sk_name):
                skipped_internal += 1
                continue
            if sk_name in INSTALLER_PINNED_RUNTIME_SKILLS:
                continue
            existing_addon_manifest = (
                (oc_catalog_skills / sk_name / "zalo-addon.json")
                if oc_catalog_skills and (oc_catalog_skills / sk_name / "zalo-addon.json").is_file()
                else None
            )
            addon_manifest_bytes = existing_addon_manifest.read_bytes() if existing_addon_manifest else None
            copy_skill_clean(sk_dir, cache_skills_dir / sk_name)
            if addon_manifest_bytes is not None and not (cache_skills_dir / sk_name / "zalo-addon.json").is_file():
                (cache_skills_dir / sk_name / "zalo-addon.json").write_bytes(addon_manifest_bytes)
            if oc_catalog_skills:
                copy_skill_clean(sk_dir, oc_catalog_skills / sk_name)
                if addon_manifest_bytes is not None and not (oc_catalog_skills / sk_name / "zalo-addon.json").is_file():
                    (oc_catalog_skills / sk_name / "zalo-addon.json").write_bytes(addon_manifest_bytes)
            accepted.append(sk_name)
            if sk_name not in known_pack_skills:
                new_discovered.append(sk_name)

        now_iso = datetime.now(timezone.utc).isoformat()
        meta = {
            "ok": True,
            "synced_at": now_iso,
            "source": source_label,
            "repo": DEFAULT_GITHUB_REPO,
            "remote_catalog_updated": remote_catalog_cand is not None,
            "fetched_customer_skills": len(accepted),
            "new_discovered_skills": new_discovered,
            "skipped_internal_skills": skipped_internal,
            "catalog_path": str(active_catalog_path),
        }
        write_json(state_dir / "github-skills-sync.json", meta)
        if oc_root and (oc_root / "openclaw.json").is_file():
            write_json(oc_root / "module-state" / "github-skills-sync.json", meta)
        return meta


def _apply_resolved_packs(
    *,
    catalog: SkillPackCatalog,
    sources: list[Path],
    requested_packs: list[str],
    extra_direct_skills: list[str],
    oc_root: Path | None,
    home: Path,
    state_dir: Path,
    explicit_oc_root: bool,
    skip_global_agents: bool,
    auto_global_if_under_home: bool,
    dry_run: bool,
) -> dict:
    expanded_packs = catalog.expand_pack_ids(requested_packs)
    skills = catalog.resolve_skills(requested_packs, sources=sources)
    for ex_sk in extra_direct_skills:
        if not catalog.is_excluded(ex_sk) and ex_sk not in skills and locate_skill_in_sources(ex_sk, sources) is not None:
            skills.append(ex_sk)
    catalog.validate_sources(skills, sources)

    targets: list[tuple[str, Path]] = []
    if oc_root and ((oc_root / "openclaw.json").is_file() or (oc_root / "workspace").is_dir() or explicit_oc_root):
        targets.append(("openclaw", oc_root / "workspace" / "skills"))
    allow_global = not skip_global_agents
    if allow_global and auto_global_if_under_home and oc_root is not None:
        allow_global = is_real_home_install(oc_root, home)
    if allow_global:
        targets.append(("codex", home / ".codex" / "skills"))
        targets.append(("antigravity", home / ".agents" / "skills"))

    if not targets:
        raise SystemExit("No target skill directories resolved")

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "packs": expanded_packs,
            "skill_count": len(skills),
            "skills": skills,
            "targets": {k: str(v) for k, v in targets},
        }

    synced_targets: dict[str, str] = {}
    for label, target_root in targets:
        target_root.mkdir(parents=True, exist_ok=True)
        for sk in skills:
            src_sk = locate_skill_in_sources(sk, sources)
            if src_sk is not None:
                copy_skill_clean(src_sk, target_root / sk)
        synced_targets[label] = str(target_root)

    now_iso = datetime.now(timezone.utc).isoformat()
    for pid in expanded_packs:
        pack_meta = catalog.get_pack(pid)
        pack_skills = catalog.resolve_skills([pid], sources=sources)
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
        if oc_root and ((oc_root / "openclaw.json").is_file() or explicit_oc_root):
            write_json(oc_root / "module-state" / f"{pid}.json", receipt_data)

    zalo_addons_summary = _maybe_apply_zalo_skill_addons(oc_root=oc_root, home=home, sources=sources)
    codex_guard_summary = (
        _maybe_apply_codex_context_guard(home=home, state_dir=state_dir, sources=sources)
        if allow_global
        else None
    )

    out_payload: dict[str, Any] = {
        "ok": True,
        "packs": expanded_packs,
        "skill_count": len(skills),
        "skills": skills,
        "targets": synced_targets,
    }
    if zalo_addons_summary is not None:
        out_payload["zalo_addons"] = zalo_addons_summary
    if codex_guard_summary is not None:
        out_payload["codex_context_guard"] = codex_guard_summary
    return out_payload


def _maybe_apply_codex_context_guard(home: Path, state_dir: Path, sources: list[Path]) -> dict[str, Any] | None:
    """Sync cau-hinh-alt-codex into isolated EmTroLy Codex homes and enforce universal context-window guards on existing config.toml files."""
    skill_dir = locate_skill_in_sources("cau-hinh-alt-codex", sources)
    if skill_dir is None:
        return None
    guard_script = skill_dir / "scripts" / "apply_codex_context_guard.py"
    if not guard_script.is_file():
        return None

    candidate_homes: list[Path] = [
        home / ".codex",
        state_dir / "Codex",
        state_dir / "codex-home",
        home / ".local" / "share" / "installer_emtroly" / "codex-home",
    ]
    for profiles_parent in (
        state_dir.parent,
        home / ".local" / "state",
        home / "AppData" / "Local",
    ):
        try:
            if profiles_parent.is_dir():
                for prod_dir in sorted(profiles_parent.iterdir()):
                    prof_root = prod_dir / "codex-profiles"
                    if prof_root.is_dir():
                        for prof in sorted(prof_root.iterdir()):
                            candidate_homes.append(prof / ".codex")
        except OSError:
            pass

    existing_configs: list[Path] = []
    seen_cfg: set[str] = set()
    for c_home in candidate_homes:
        try:
            cfg = c_home / "config.toml"
            if not cfg.is_file() or cfg.is_symlink():
                continue
            norm = os.path.normcase(str(cfg.resolve()))
            if norm in seen_cfg:
                continue
            seen_cfg.add(norm)
            existing_configs.append(cfg)
            if c_home.resolve() != (home / ".codex").resolve():
                copy_skill_clean(skill_dir, c_home / "skills" / "cau-hinh-alt-codex")
        except OSError:
            continue

    if not existing_configs:
        return None

    try:
        spec = importlib.util.spec_from_file_location("_emtroly_codex_ctx_guard", guard_script)
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        desired = dict(mod.PRESETS["universal"])
        applied = 0
        checked = 0
        for cfg in existing_configs:
            res = mod.process_single_config(
                config_path=cfg,
                desired=desired,
                preset_name="universal",
                apply_changes=True,
                follow_symlinks=False,
            )
            checked += 1
            if res.get("applied"):
                applied += 1
        return {"ok": True, "checked_configs": checked, "updated_configs": applied, "preset": "universal"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:200]}


def _maybe_apply_zalo_skill_addons(oc_root: Path | None, home: Path, sources: list[Path]) -> dict[str, Any] | None:
    """When Zalo User (`zalouser`) is configured on `oc_root`, auto-apply any discovered `zalo-addon.json` skills."""
    if not oc_root or not (oc_root / "openclaw.json").is_file():
        return None
    try:
        oc_cfg = read_json(oc_root / "openclaw.json")
    except Exception:
        return None
    if not isinstance(oc_cfg, dict):
        return None
    has_zalouser = bool(
        oc_cfg.get("channels", {}).get("zalouser", {}).get("enabled")
        or "zalouser" in (oc_cfg.get("plugins", {}).get("entries") or {})
    )
    if not has_zalouser:
        return None

    runner: Path | None = None
    for cand in (
        HERE.parent / "zalo" / "run_zalo_addons.py",
        oc_root / "module-catalog" / "zalo" / "run_zalo_addons.py",
        oc_root / "zalo" / "run_zalo_addons.py",
    ):
        if cand.is_file():
            runner = cand
            break
    if runner is None:
        return None

    if getattr(sys, "frozen", False):
        py_cmd = [sys.executable, "--run-python-script", str(runner)]
    else:
        py_cmd = [sys.executable, "-X", "utf8", str(runner)]
    cmd = [
        *py_cmd,
        "--root",
        str(oc_root),
        "--home",
        str(home),
        "--apply",
        "--json",
    ]
    for src in sources:
        if src.is_dir():
            cmd.extend(["--skills-source", str(src)])
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            stdin=subprocess.DEVNULL,
        )
        if proc.returncode == 0 and "{" in (proc.stdout or ""):
            raw_out = (proc.stdout or "").strip()
            parsed = json.loads(raw_out[raw_out.index("{"):])
            return {
                "ok": True,
                "addon_count": parsed.get("addon_count", 0),
                "applied_count": parsed.get("applied_count", 0),
            }
        return {"ok": False, "returncode": proc.returncode}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:200]}


def cmd_apply(args: argparse.Namespace) -> int:
    custom_home = bool(args.home)
    home = resolve_home(args.home)
    state_dir = resolve_emtroly_state_dir(home, custom_home)
    oc_root = resolve_openclaw_root(args.openclaw_root, home)
    base_catalog_path = resolve_catalog_file(args.catalog_file, oc_root, state_dir=state_dir)

    github_meta = None
    has_local_test_zip = bool((args.zip_file or "").strip() or os.environ.get("EMTROLY_TEST_SKILLS_ZIP", "").strip())
    is_hermetic_temp = False
    if args.auto_global_if_under_home and oc_root is not None and not has_local_test_zip:
        is_hermetic_temp = not is_real_home_install(oc_root, home)
    live_disabled = (os.environ.get("TEST_MODE") == "1" or os.environ.get("EMTROLY_DISABLE_LIVE_SKILL_SYNC") == "1") and not has_local_test_zip
    if args.pull_github_best_effort and not args.dry_run and not is_hermetic_temp and not live_disabled:
        try:
            github_meta = pull_github_skills_into_cache(
                catalog_path=base_catalog_path,
                state_dir=state_dir,
                oc_root=oc_root,
                zip_url=args.github_zip_url or DEFAULT_GITHUB_ZIP_URL,
                local_zip_file=args.zip_file or "",
                timeout_sec=args.timeout,
            )
            base_catalog_path = Path(github_meta["catalog_path"])
        except Exception as exc:
            github_meta = {"ok": False, "fallback_offline": True, "reason": str(exc)}

    catalog = SkillPackCatalog(base_catalog_path)
    sources = resolve_skills_sources(args.skills_source, oc_root, state_dir=state_dir)

    requested = list(args.pack or [])
    if not requested:
        requested = [catalog.default_install_pack]
    if args.include_zalo and catalog.default_zalo_pack not in requested:
        requested.append(catalog.default_zalo_pack)
    if args.sync_installed_packs:
        for prev_id in discover_previously_enabled_packs(state_dir, oc_root, catalog):
            if prev_id not in requested:
                requested.append(prev_id)

    result = _apply_resolved_packs(
        catalog=catalog,
        sources=sources,
        requested_packs=requested,
        extra_direct_skills=[],
        oc_root=oc_root,
        home=home,
        state_dir=state_dir,
        explicit_oc_root=bool(args.openclaw_root),
        skip_global_agents=args.skip_global_agents,
        auto_global_if_under_home=args.auto_global_if_under_home,
        dry_run=args.dry_run,
    )
    if github_meta is not None:
        result["github_sync"] = github_meta

    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    elif args.dry_run:
        print(f"dry_run_ok packs={','.join(result['packs'])} skills={result['skill_count']}")
    else:
        print(f"applied_packs={','.join(result['packs'])} skills={result['skill_count']} targets={','.join(result['targets'].keys())}")
    return 0


def cmd_sync_github(args: argparse.Namespace) -> int:
    custom_home = bool(args.home)
    home = resolve_home(args.home)
    state_dir = resolve_emtroly_state_dir(home, custom_home)
    oc_root = resolve_openclaw_root(args.openclaw_root, home)
    base_catalog_path = resolve_catalog_file(args.catalog_file, oc_root, state_dir=state_dir)

    gh_meta = pull_github_skills_into_cache(
        catalog_path=base_catalog_path,
        state_dir=state_dir,
        oc_root=oc_root,
        zip_url=args.github_zip_url or DEFAULT_GITHUB_ZIP_URL,
        local_zip_file=args.zip_file or "",
        timeout_sec=args.timeout,
    )
    catalog = SkillPackCatalog(Path(gh_meta["catalog_path"]))
    sources = resolve_skills_sources(args.skills_source, oc_root, state_dir=state_dir)

    if args.apply_all or not args.pack:
        requested = ["skill-pack-all-customer"]
    else:
        requested = list(args.pack)
        for prev_id in discover_previously_enabled_packs(state_dir, oc_root, catalog):
            if prev_id not in requested:
                requested.append(prev_id)

    applied = _apply_resolved_packs(
        catalog=catalog,
        sources=sources,
        requested_packs=requested,
        extra_direct_skills=list(gh_meta.get("new_discovered_skills") or []),
        oc_root=oc_root,
        home=home,
        state_dir=state_dir,
        explicit_oc_root=bool(args.openclaw_root),
        skip_global_agents=args.skip_global_agents,
        auto_global_if_under_home=args.auto_global_if_under_home,
        dry_run=False,
    )
    combined = {
        **applied,
        "synced_at": gh_meta["synced_at"],
        "repo": gh_meta["repo"],
        "fetched_customer_skills": gh_meta["fetched_customer_skills"],
        "new_discovered_skills": gh_meta["new_discovered_skills"],
        "remote_catalog_updated": gh_meta["remote_catalog_updated"],
    }
    if args.json:
        print(json.dumps(combined, ensure_ascii=False))
    else:
        print(
            f"github_sync=ok fetched={gh_meta['fetched_customer_skills']} "
            f"new={len(gh_meta['new_discovered_skills'])} applied={applied['skill_count']}"
        )
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    custom_home = bool(args.home)
    home = resolve_home(args.home)
    state_dir = resolve_emtroly_state_dir(home, custom_home)
    oc_root = resolve_openclaw_root(args.openclaw_root, home)
    catalog_path = resolve_catalog_file(args.catalog_file, oc_root, state_dir=state_dir)
    catalog = SkillPackCatalog(catalog_path)
    try:
        sources = resolve_skills_sources(None, oc_root, state_dir=state_dir)
    except SystemExit:
        sources = None

    sync_meta = {}
    for cand_meta in (
        state_dir / "github-skills-sync.json",
        (oc_root / "module-state" / "github-skills-sync.json") if oc_root else None,
    ):
        if cand_meta and cand_meta.is_file():
            try:
                sync_meta = read_json(cand_meta)
                break
            except Exception:
                pass

    pack_ids = list(args.pack or list(catalog.packs.keys()))
    items = []
    for pid in pack_ids:
        meta = catalog.get_pack(pid)
        sk_list = catalog.resolve_skills([pid], sources=sources)
        inst = is_pack_installed(catalog, pid, oc_root, home, state_dir, sources=sources)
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
        print(json.dumps({
            "ok": True,
            "openclaw_root": str(oc_root) if oc_root else "",
            "last_github_sync": sync_meta,
            "packs": items,
        }, ensure_ascii=False))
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
        if catalog.is_excluded(child.name) and child.name not in protected:
            shutil.rmtree(child)
            removed.append(child.name)
    print(f"pruned_internal_skills={len(removed)}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply & live-sync customer skill packs across OpenClaw, Codex CLI, and Antigravity IDE.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_apply = sub.add_parser("apply")
    p_apply.add_argument("--pack", action="append", default=[])
    p_apply.add_argument("--include-zalo", action="store_true")
    p_apply.add_argument("--sync-installed-packs", action="store_true")
    p_apply.add_argument("--pull-github-best-effort", action="store_true")
    p_apply.add_argument("--github-zip-url", default=DEFAULT_GITHUB_ZIP_URL)
    p_apply.add_argument("--zip-file", default="")
    p_apply.add_argument("--timeout", type=int, default=25)
    p_apply.add_argument("--openclaw-root", default="")
    p_apply.add_argument("--home", default="")
    p_apply.add_argument("--catalog-file", default="")
    p_apply.add_argument("--skills-source", default="")
    p_apply.add_argument("--skip-global-agents", action="store_true")
    p_apply.add_argument("--auto-global-if-under-home", action="store_true")
    p_apply.add_argument("--dry-run", action="store_true")
    p_apply.add_argument("--json", action="store_true")

    p_sync = sub.add_parser("sync-github")
    p_sync.add_argument("--pack", action="append", default=[])
    p_sync.add_argument("--apply-all", action="store_true")
    p_sync.add_argument("--github-zip-url", default=DEFAULT_GITHUB_ZIP_URL)
    p_sync.add_argument("--zip-file", default="")
    p_sync.add_argument("--timeout", type=int, default=30)
    p_sync.add_argument("--openclaw-root", default="")
    p_sync.add_argument("--home", default="")
    p_sync.add_argument("--catalog-file", default="")
    p_sync.add_argument("--skills-source", default="")
    p_sync.add_argument("--skip-global-agents", action="store_true")
    p_sync.add_argument("--auto-global-if-under-home", action="store_true")
    p_sync.add_argument("--json", action="store_true")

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
    if args.command == "sync-github":
        return cmd_sync_github(args)
    if args.command == "status":
        return cmd_status(args)
    return cmd_prune_bundle(args)


if __name__ == "__main__":
    raise SystemExit(main())
