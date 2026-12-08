#!/usr/bin/env python3
"""Universal Skill-Driven Zalo User Addon Loader (`zalo-addon.json`).

How it works:
  1. Discovers every skill containing `zalo-addon.json` across:
     - Live GitHub skill cache (`<emtroly-state>/github-skills-cache/skills/*/zalo-addon.json`)
     - Active OpenClaw workspace (`<openclaw-root>/workspace/skills/*/zalo-addon.json`)
     - Bundled installer catalog (`<repo-or-catalog>/native/skills/*/zalo-addon.json`)
  2. Merges defaults from `profiles/zalo-addons.json` and per-instance overrides in
     `<openclaw-root>/state/zalo-addons-state.json`.
  3. Deploys the unified `emtroly-zalo-suite` runtime plugin + version-adaptive `@openclaw/zalouser`
     bridge when any suite feature is enabled, and runs any custom addon actions:
     - Declarative `suite_feature` toggle in `<openclaw-root>/state/zalo-suite-config.json`
     - Declarative `plugin_dir` registration into `<openclaw-root>/tools/<plugin_id>`
     - Declarative `agents_md_rule` / `agents_md_file` managed block in `<openclaw-root>/workspace/AGENTS.md`
     - Custom `install_script` (`.py`, `.mjs`, `.js`) inside a fail-safe sandbox that backs up and
       restores `openclaw.json` automatically if an individual experimental addon fails.

Adding a brand-new Zalo feature in the future requires ONLY pushing a skill folder with
`SKILL.md` + `zalo-addon.json` to `nhuanlaptrinh/skills` (zero installer `.exe` rebuild needed).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
SAFE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")

DEFAULT_SUITE_CONFIG: dict[str, Any] = {
    "version": 1,
    "features": {
        "phone_and_members": True,
        "delivery_guard": True,
        "human_takeover": True,
        "auto_bind_owner": True,
        "watchdog_and_rotation": True,
        "voice_stt": True,
        "silent_group_archive": True,
    },
    "humanTakeover": {
        "pauseMinutes": 20,
        "excludedContacts": [],
    },
    "deliveryGuard": {
        "maxChunkChars": 1000,
        "cleanMarkdown": True,
        "retryCount": 2,
    },
    "phoneLookup": {
        "cooldownSeconds": 15,
        "maxPerHour": 12,
    },
    "contextRotation": {
        "maxTokens": 70000,
        "maxTranscriptBytes": 390000,
        "minIdleSeconds": 45,
    },
    "silentArchive": {
        "retentionDays": 30,
        "groups": [],
    },
}


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        try:
            os.chmod(tmp_path, 0o600)
        except OSError:
            pass
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)


def resolve_home(explicit_home: str | None = None) -> Path:
    if explicit_home:
        return Path(os.path.expandvars(explicit_home)).expanduser().resolve()
    return Path.home().resolve()


def resolve_emtroly_state_dir(home: Path, custom_home: bool = False) -> Path:
    if custom_home:
        return home / ".emtroly"
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app:
            return Path(local_app) / "EmTroLy"
        return home / "AppData" / "Local" / "EmTroLy"
    return home / ".local" / "share" / "installer_emtroly"


def resolve_openclaw_root(explicit_root: str | None, home: Path) -> Path:
    if explicit_root:
        return Path(os.path.expandvars(explicit_root)).expanduser().resolve()
    for env_key in ("OPENCLAW_STATE_DIR", "OPENCLAW_ROOT"):
        val = os.environ.get(env_key, "").strip()
        if val:
            cand = Path(os.path.expandvars(val)).expanduser().resolve()
            if (cand / "openclaw.json").is_file() or (cand / "workspace").is_dir():
                return cand
    for cand in (home / "openclaw", home / ".openclaw", *sorted(home.glob(".openclaw-member-*"))):
        if (cand / "openclaw.json").is_file():
            return cand.resolve()
    raise FileNotFoundError("Không tìm thấy thư mục cài đặt OpenClaw (openclaw.json).")


def _resolve_real_python_exe(home: Path | None = None) -> str:
    """Return a real Python interpreter (never a frozen PyInstaller GUI binary)."""
    if not getattr(sys, "frozen", False) and sys.executable and Path(sys.executable).is_file():
        return sys.executable
    resolved_home = home or Path.home()
    dep_root = resolved_home / ".local" / "share" / "installer_emtroly" / "dependencies"
    if dep_root.is_dir():
        for d in sorted(dep_root.glob("python*"), reverse=True):
            for cand in (d / "bin" / "python3.12", d / "bin" / "python3", d / "python.exe"):
                if cand.is_file():
                    return str(cand.resolve())
    for name in ("python3.12", "python3", "python"):
        found = shutil.which(name)
        if found:
            return str(Path(found).resolve())
    return sys.executable


def _python_script_cmd(script_path: Path, home: Path | None = None) -> list[str]:
    real_py = _resolve_real_python_exe(home)
    if getattr(sys, "frozen", False) and real_py == sys.executable:
        return [sys.executable, "--run-python-script", str(script_path)]
    return [real_py, "-X", "utf8", str(script_path)]


def resolve_runtime_binaries(root: Path, explicit_node: str = "", explicit_cli: str = "") -> tuple[str, str]:
    node_bin = explicit_node.strip() or os.environ.get("OPENCLAW_NODE_EXE", "").strip()
    cli_entry = explicit_cli.strip() or os.environ.get("OPENCLAW_CLI_ENTRY", "").strip()

    inst_file = root / "installer-instance.json"
    if inst_file.is_file():
        try:
            inst = read_json(inst_file)
            if not node_bin and inst.get("node") and Path(str(inst["node"])).is_file():
                node_bin = str(Path(str(inst["node"])).resolve())
            if not cli_entry and inst.get("cli_entry") and Path(str(inst["cli_entry"])).is_file():
                cli_entry = str(Path(str(inst["cli_entry"])).resolve())
        except Exception:
            pass

    if not node_bin:
        if os.name == "nt":
            local_app = os.environ.get("LOCALAPPDATA", "").strip()
            if local_app:
                dep_base = Path(local_app) / "MemberInstaller" / "dependencies"
                if dep_base.is_dir():
                    for d in sorted(dep_base.glob("node-v*"), reverse=True):
                        cand = d / "node.exe"
                        if cand.is_file():
                            node_bin = str(cand.resolve())
                            break
        else:
            dep_base = Path.home() / ".local" / "share" / "installer_emtroly" / "dependencies"
            if dep_base.is_dir():
                for d in sorted(dep_base.glob("node-v*"), reverse=True):
                    cand = d / "bin" / "node"
                    if cand.is_file():
                        node_bin = str(cand.resolve())
                        break
        if not node_bin:
            found = shutil.which("node.exe" if os.name == "nt" else "node") or shutil.which("node")
            if found:
                node_bin = str(Path(found).resolve())

    if not cli_entry:
        runtime_candidates = sorted((root / "runtime").glob("*/node_modules/openclaw/openclaw.mjs"), reverse=True) if (root / "runtime").is_dir() else []
        for cand in (
            *runtime_candidates,
            root / "npm" / "node_modules" / "openclaw" / "openclaw.mjs",
            Path(os.environ.get("APPDATA", "")) / "npm" / "node_modules" / "openclaw" / "openclaw.mjs" if os.name == "nt" else Path("/nonexistent"),
        ):
            if cand.is_file():
                cli_entry = str(cand.resolve())
                break

    return node_bin, cli_entry


def discover_zalouser_package_dir(root: Path, explicit_source: str = "") -> Path | None:
    """Locate the active `@openclaw/zalouser` package directory inside `<root>` or explicit source."""
    candidates: list[Path] = []
    if explicit_source.strip():
        src = Path(os.path.expandvars(explicit_source.strip())).expanduser()
        if src.exists():
            resolved = src.resolve()
            for parent in (resolved, *resolved.parents):
                pkg_json = parent / "package.json"
                if pkg_json.is_file():
                    try:
                        if read_json(pkg_json).get("name") == "@openclaw/zalouser":
                            return parent
                    except Exception:
                        pass
            candidates.append(resolved)

    # Search OpenClaw's managed npm plugin projects inside `<root>`
    npm_projects = root / "npm" / "projects"
    if npm_projects.is_dir():
        for proj in sorted(npm_projects.glob("openclaw-zalouser-*"), key=lambda p: p.stat().st_mtime, reverse=True):
            cand = proj / "node_modules" / "@openclaw" / "zalouser"
            if (cand / "package.json").is_file():
                candidates.append(cand.resolve())
            elif (proj / "package.json").is_file():
                try:
                    if read_json(proj / "package.json").get("name") == "@openclaw/zalouser":
                        candidates.append(proj.resolve())
                except Exception:
                    pass

    for ext_cand in (
        root / "extensions" / "zalouser",
        root / "plugins" / "zalouser",
        root / "node_modules" / "@openclaw" / "zalouser",
    ):
        if (ext_cand / "package.json").is_file():
            candidates.append(ext_cand.resolve())

    return candidates[0] if candidates else None


def resolve_addons_catalog(root: Path, emtroly_state: Path) -> dict[str, Any]:
    for cand in (
        emtroly_state / "github-skills-cache" / "zalo-addons.json",
        emtroly_state / "github-skills-cache" / "profiles" / "zalo-addons.json",
        root / "module-catalog" / "profiles" / "zalo-addons.json",
        root / "profiles" / "zalo-addons.json",
        REPO_ROOT / "profiles" / "zalo-addons.json",
    ):
        if cand.is_file():
            try:
                doc = read_json(cand)
                if isinstance(doc, dict):
                    return doc
            except Exception:
                continue
    return {"version": 1, "auto_discover_skill_addons": True, "addons": []}


def discover_skill_addons(
    root: Path,
    emtroly_state: Path,
    extra_skills_dirs: list[Path] | None = None,
) -> list[dict[str, Any]]:
    """Discover all skills with `zalo-addon.json` (live GitHub cache > workspace > bundled)."""
    catalog = resolve_addons_catalog(root, emtroly_state)
    catalog_by_id: dict[str, dict[str, Any]] = {}
    for idx, entry in enumerate(catalog.get("addons") or []):
        if isinstance(entry, dict) and SAFE_ID_RE.match(str(entry.get("id") or "")):
            aid = str(entry["id"])
            catalog_by_id[aid] = {**entry, "order": int(entry.get("order", (idx + 1) * 10))}

    search_roots: list[tuple[str, Path]] = []
    for extra in extra_skills_dirs or []:
        if extra and extra.is_dir():
            search_roots.append(("explicit", extra.resolve()))
    gh_cache = emtroly_state / "github-skills-cache" / "skills"
    if gh_cache.is_dir():
        search_roots.append(("github-cache", gh_cache.resolve()))
    ws_skills = root / "workspace" / "skills"
    if ws_skills.is_dir():
        search_roots.append(("workspace", ws_skills.resolve()))
    for bundled in (
        root / "module-catalog" / "skills",
        REPO_ROOT / "native" / "skills",
        REPO_ROOT / "modules" / "zalo-personal" / "skills",
    ):
        if bundled.is_dir():
            search_roots.append(("bundled", bundled.resolve()))

    discovered: dict[str, dict[str, Any]] = {}
    auto_discover = catalog.get("auto_discover_skill_addons", True) is not False

    for source_tier, skills_root in search_roots:
        for addon_manifest in sorted(skills_root.glob("*/zalo-addon.json")):
            skill_dir = addon_manifest.parent
            if skill_dir.is_symlink() or addon_manifest.is_symlink():
                continue
            try:
                spec = read_json(addon_manifest)
            except Exception:
                continue
            if not isinstance(spec, dict):
                continue
            addon_id = str(spec.get("id") or skill_dir.name).strip()
            if not SAFE_ID_RE.match(addon_id):
                continue
            if addon_id in discovered:
                continue
            if not auto_discover and addon_id not in catalog_by_id:
                continue

            cat_meta = catalog_by_id.get(addon_id, {})
            merged: dict[str, Any] = {
                "id": addon_id,
                "title": str(spec.get("title") or cat_meta.get("title") or addon_id),
                "description": str(spec.get("description") or cat_meta.get("description") or ""),
                "version": str(spec.get("version") or "1.0.0"),
                "default_enabled": bool(
                    cat_meta["default_enabled"]
                    if "default_enabled" in cat_meta
                    else spec.get("default_enabled", True)
                ),
                "order": int(spec.get("order", cat_meta.get("order", 100))),
                "suite_feature": str(spec.get("suite_feature") or cat_meta.get("suite_feature") or "").strip(),
                "plugin_dir": str(spec.get("plugin_dir") or "").strip(),
                "agents_md_rule": str(spec.get("agents_md_rule") or "").strip(),
                "agents_md_file": str(spec.get("agents_md_file") or "").strip(),
                "install_script": str(spec.get("install_script") or "").strip(),
                "skill_dir": str(skill_dir.resolve()),
                "source_tier": source_tier,
            }
            discovered[addon_id] = merged

    # Also synthesize virtual entries for catalog items if skill folder hasn't been copied yet
    for aid, cat_meta in catalog_by_id.items():
        if aid not in discovered and cat_meta.get("suite_feature"):
            discovered[aid] = {
                "id": aid,
                "title": str(cat_meta.get("title") or aid),
                "description": str(cat_meta.get("description") or ""),
                "version": "1.0.0",
                "default_enabled": bool(cat_meta.get("default_enabled", True)),
                "order": int(cat_meta.get("order", 100)),
                "suite_feature": str(cat_meta["suite_feature"]),
                "plugin_dir": "",
                "agents_md_rule": "",
                "agents_md_file": "",
                "install_script": "",
                "skill_dir": "",
                "source_tier": "catalog-builtin",
            }

    return sorted(discovered.values(), key=lambda item: (int(item["order"]), item["id"]))


def load_addons_state(root: Path) -> dict[str, Any]:
    state_file = root / "state" / "zalo-addons-state.json"
    if state_file.is_file():
        try:
            doc = read_json(state_file)
            if isinstance(doc, dict):
                doc.setdefault("overrides", {})
                doc.setdefault("installed", {})
                return doc
        except Exception:
            pass
    return {"version": 1, "overrides": {}, "installed": {}}


def is_addon_enabled(addon: dict[str, Any], state_doc: dict[str, Any]) -> bool:
    overrides = state_doc.get("overrides") or {}
    aid = addon["id"]
    if aid in overrides and isinstance(overrides[aid], bool):
        return overrides[aid]
    return bool(addon.get("default_enabled", True))


def sync_skill_to_workspace(root: Path, addon: dict[str, Any]) -> None:
    skill_dir_str = addon.get("skill_dir") or ""
    if not skill_dir_str:
        return
    src = Path(skill_dir_str)
    if not src.is_dir():
        return
    ws_skills = root / "workspace" / "skills"
    dst = ws_skills / addon["id"]
    if src.resolve() == dst.resolve():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() and not dst.is_symlink():
        shutil.rmtree(dst)
    shutil.copytree(
        src,
        dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".env", "*.secret", "*.token", ".git"),
    )


def inject_agents_md_block(root: Path, addon_id: str, content: str) -> None:
    clean = content.strip()
    if not clean:
        return
    ws = root / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    agents_md = ws / "AGENTS.md"
    if agents_md.is_symlink():
        return
    start_m = f"<!-- zalo-addon:{addon_id}:start -->"
    end_m = f"<!-- zalo-addon:{addon_id}:end -->"
    block = f"{start_m}\n{clean}\n{end_m}"
    existing = agents_md.read_text(encoding="utf-8") if agents_md.is_file() else ""
    if start_m in existing and end_m in existing:
        updated = re.sub(
            re.escape(start_m) + r".*?" + re.escape(end_m),
            lambda _: block,
            existing,
            flags=re.DOTALL,
        )
    else:
        updated = (existing.rstrip() + "\n\n" if existing.strip() else "") + block + "\n"
    if updated != existing:
        agents_md.write_text(updated, encoding="utf-8")


def register_openclaw_plugin_dir(
    root: Path,
    plugin_src_dir: Path,
    extra_settings: dict[str, Any] | None = None,
    node_bin: str = "",
    cli_entry: str = "",
) -> str:
    manifest_file = plugin_src_dir / "openclaw.plugin.json"
    if not manifest_file.is_file():
        raise ValueError(f"Thiếu openclaw.plugin.json trong {plugin_src_dir}")
    manifest = read_json(manifest_file)
    plugin_id = str(manifest.get("id") or "").strip()
    if not SAFE_ID_RE.match(plugin_id):
        raise ValueError(f"Plugin ID không hợp lệ: {plugin_id!r}")

    target_dir = (root / "tools" / plugin_id).resolve()
    if plugin_src_dir.resolve() != target_dir:
        if target_dir.exists():
            shutil.rmtree(target_dir)
        target_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            plugin_src_dir,
            target_dir,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"),
        )

    if extra_settings is not None:
        write_json_atomic(target_dir / "settings.json", extra_settings)

    linked_via_cli = False
    if node_bin and cli_entry and Path(node_bin).is_file() and Path(cli_entry).is_file():
        cli_env = {
            **os.environ,
            "OPENCLAW_STATE_DIR": str(root),
            "OPENCLAW_CONFIG_PATH": str(root / "openclaw.json"),
        }
        cli_env.pop("OPENCLAW_HOME", None)
        cli_env.pop("OPENCLAW_PROFILE", None)
        try:
            r1 = subprocess.run(
                [node_bin, cli_entry, "plugins", "install", "--link", str(target_dir), "--force", "--accept-capabilities"],
                env=cli_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
            )
            r2 = subprocess.run(
                [node_bin, cli_entry, "plugins", "enable", plugin_id, "--accept-capabilities"],
                env=cli_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
            )
            linked_via_cli = r1.returncode == 0 and r2.returncode == 0
        except Exception:
            linked_via_cli = False

    cfg_path = root / "openclaw.json"
    cfg = read_json(cfg_path)
    plugins = cfg.setdefault("plugins", {})
    load_obj = plugins.setdefault("load", {})
    raw_paths = [str(p) for p in (load_obj.get("paths") or []) if str(p).strip()]
    norm_existing = {Path(p).resolve().as_posix().lower() for p in raw_paths if Path(p).exists()}
    target_posix = target_dir.as_posix()
    if target_posix.lower() not in norm_existing and str(target_dir) not in raw_paths and target_posix not in raw_paths:
        raw_paths.append(target_posix)
    load_obj["paths"] = raw_paths

    allow_list = plugins.get("allow")
    if isinstance(allow_list, list) and allow_list and plugin_id not in allow_list:
        allow_list.append(plugin_id)

    entries = plugins.setdefault("entries", {})
    entry = entries.setdefault(plugin_id, {})
    entry["enabled"] = True

    if not linked_via_cli or cfg != read_json(cfg_path):
        write_json_atomic(cfg_path, cfg)
    return plugin_id


def merge_suite_config(root: Path, enabled_features: dict[str, bool]) -> Path:
    cfg_file = root / "state" / "zalo-suite-config.json"
    current: dict[str, Any] = {}
    if cfg_file.is_file():
        try:
            loaded = read_json(cfg_file)
            if isinstance(loaded, dict):
                current = loaded
        except Exception:
            current = {}

    merged = json.loads(json.dumps(DEFAULT_SUITE_CONFIG))
    for section in ("humanTakeover", "deliveryGuard", "phoneLookup", "contextRotation", "silentArchive"):
        if isinstance(current.get(section), dict):
            merged[section].update(current[section])
    if isinstance(current.get("features"), dict):
        merged["features"].update(current["features"])
    for feat_key, feat_val in enabled_features.items():
        merged["features"][feat_key] = bool(feat_val)

    write_json_atomic(cfg_file, merged)
    return cfg_file


def deploy_emtroly_zalo_suite(
    root: Path,
    zalo_pkg_dir: Path | None,
    node_bin: str,
    cli_entry: str,
    enabled_features: dict[str, bool],
) -> dict[str, Any]:
    """Deploy the unified `emtroly-zalo-suite` OpenClaw plugin + content-anchored `@openclaw/zalouser` bridge."""
    suite_cfg_path = merge_suite_config(root, enabled_features)
    suite_dir = HERE / "emtroly_zalo_suite"
    if not (suite_dir / "plugin" / "openclaw.plugin.json").is_file():
        for alt in (
            root / "module-catalog" / "zalo" / "emtroly_zalo_suite",
            root / "zalo" / "emtroly_zalo_suite",
        ):
            if (alt / "plugin" / "openclaw.plugin.json").is_file():
                suite_dir = alt
                break

    plugin_id = register_openclaw_plugin_dir(
        root,
        suite_dir / "plugin",
        extra_settings={
            "pluginId": "emtroly-zalo-suite",
            "runtimeRoot": str(root),
            "pythonExe": _resolve_real_python_exe(root.parent),
            "nodeExe": node_bin,
            "cliEntry": cli_entry,
            "zaloAccount": "default",
            "agentId": "main",
        },
        node_bin=node_bin,
        cli_entry=cli_entry,
    )

    # Inject concise workspace guidance so the AI assistant knows all 7 Zalo capabilities & tools
    suite_guidance = (
        "## Bộ Tính Năng Mở Rộng Zalo Cá Nhân (`emtroly-zalo-suite`)\n"
        "- **Tra SĐT & Thành viên nhóm Zalo** (chỉ thực hiện cho Chủ sở hữu trong DM): dùng tool `zalouser_find_user_by_phone` (báo tên & ID tìm được để Chủ xác nhận trước khi nhắn, không tra hàng loạt) và `zalouser_get_group_members`.\n"
        "- **Gửi file đính kèm ổn định qua Zalo**: khi cần gửi PDF, Word, Excel, Ảnh, MP3, MP4 qua Zalo, ưu tiên dùng tool `zalouser_send_file`.\n"
        "- **Quản lý Nhường lời Chủ thật (`Human Takeover`), Loại trừ người thân & Ghi chép nhóm ngầm (`Silent Group Archive`)**: khi Chủ sở hữu yêu cầu tạm dừng/tiếp tục bot ở 1 cuộc hội thoại, thêm/bớt người thân không tự trả lời, bật/tắt ghi chép ngầm 1 nhóm Zalo, hoặc hỏi *“Tóm tắt nội dung nhóm X hôm nay”*, gọi ngay tool `zalouser_manage_suite`.\n"
        "- **Tin nhắn thoại Zalo**: nội dung `[Tin nhắn thoại Zalo]: ...` đã được hệ thống chuyển từ giọng nói sang chữ tự động, hãy trả lời tự nhiên vào đúng ý người gửi."
    )
    inject_agents_md_block(root, "emtroly-zalo-suite", suite_guidance)

    bridge_result: dict[str, Any] = {"status": "skipped_no_zalouser_pkg"}
    if zalo_pkg_dir and zalo_pkg_dir.is_dir():
        sys.path.insert(0, str(suite_dir))
        import patch_zalouser_bridge  # type: ignore

        bridge_result = patch_zalouser_bridge.apply_bridge_patches(
            zalo_pkg_dir=zalo_pkg_dir,
            openclaw_root=root,
            node_bin=node_bin,
        )

    return {
        "plugin_id": plugin_id,
        "suite_config": str(suite_cfg_path),
        "bridge": bridge_result,
    }


def validate_openclaw_config_json(cfg_path: Path) -> bool:
    try:
        doc = read_json(cfg_path)
        return isinstance(doc, dict) and isinstance(doc.get("plugins", {}), dict)
    except Exception:
        return False


def run_custom_addon_script(
    addon: dict[str, Any],
    root: Path,
    zalo_pkg_dir: Path | None,
    node_bin: str,
    cli_entry: str,
    check_only: bool = False,
) -> dict[str, Any]:
    rel_script = addon.get("install_script") or ""
    skill_dir_str = addon.get("skill_dir") or ""
    if not rel_script or not skill_dir_str:
        return {"ok": True, "mode": "declarative"}

    script_path = (Path(skill_dir_str) / rel_script).resolve()
    if not script_path.is_relative_to(Path(skill_dir_str).resolve()) or not script_path.is_file():
        return {"ok": False, "error": f"install_script không hợp lệ: {rel_script}"}

    suffix = script_path.suffix.lower()
    if suffix == ".py":
        runner = _python_script_cmd(script_path, root.parent)
    elif suffix in (".mjs", ".js", ".cjs"):
        if not node_bin:
            return {"ok": False, "error": "Không tìm thấy Node.js để chạy addon script .mjs/.js"}
        runner = [node_bin, str(script_path)]
    else:
        return {"ok": False, "error": f"Định dạng install_script không hỗ trợ: {suffix}"}

    cmd = [
        *runner,
        "--openclaw-root",
        str(root),
        "--apply" if not check_only else "--check",
    ]
    if zalo_pkg_dir:
        cmd.extend(["--zalo-plugin-dir", str(zalo_pkg_dir)])
    if node_bin:
        cmd.extend(["--node", node_bin])
    if cli_entry:
        cmd.extend(["--cli-entry", cli_entry])

    env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "OPENCLAW_STATE_DIR": str(root),
        "OPENCLAW_CONFIG_PATH": str(root / "openclaw.json"),
        "ZALO_ADDON_ID": addon["id"],
    }
    if zalo_pkg_dir:
        env["ZALO_PLUGIN_DIR"] = str(zalo_pkg_dir)
    if node_bin:
        env["OPENCLAW_NODE_EXE"] = node_bin
    if cli_entry:
        env["OPENCLAW_CLI_ENTRY"] = cli_entry

    cfg_path = root / "openclaw.json"
    cfg_snapshot = cfg_path.read_bytes() if cfg_path.is_file() else None

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(Path(skill_dir_str)),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            stdin=subprocess.DEVNULL,
        )
        if proc.returncode != 0 or (cfg_snapshot is not None and not validate_openclaw_config_json(cfg_path)):
            if cfg_snapshot is not None:
                cfg_path.write_bytes(cfg_snapshot)
            err_tail = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()[-400:]
            return {"ok": False, "returncode": proc.returncode, "error": err_tail or "exit non-zero"}
        return {"ok": True, "output": (proc.stdout or "").strip()[-400:]}
    except Exception as exc:
        if cfg_snapshot is not None and cfg_path.is_file():
            cfg_path.write_bytes(cfg_snapshot)
        return {"ok": False, "error": str(exc)[:300]}


def apply_all_addons(
    root: Path,
    emtroly_state: Path,
    zalo_pkg_dir: Path | None,
    node_bin: str,
    cli_entry: str,
    extra_skills_dirs: list[Path] | None = None,
    check_only: bool = False,
) -> dict[str, Any]:
    addons = discover_skill_addons(root, emtroly_state, extra_skills_dirs=extra_skills_dirs)
    state_doc = load_addons_state(root)

    suite_features: dict[str, bool] = {}
    any_suite_enabled = False
    results: list[dict[str, Any]] = []

    for addon in addons:
        enabled = is_addon_enabled(addon, state_doc)
        feat = addon.get("suite_feature") or ""
        if feat:
            suite_features[feat] = enabled
            if enabled:
                any_suite_enabled = True

    suite_deploy_info: dict[str, Any] | None = None
    if not check_only and (any_suite_enabled or suite_features):
        if any_suite_enabled:
            suite_deploy_info = deploy_emtroly_zalo_suite(
                root=root,
                zalo_pkg_dir=zalo_pkg_dir,
                node_bin=node_bin,
                cli_entry=cli_entry,
                enabled_features=suite_features,
            )
        else:
            merge_suite_config(root, suite_features)

    now_iso = datetime.now(timezone.utc).isoformat()
    for addon in addons:
        aid = addon["id"]
        enabled = is_addon_enabled(addon, state_doc)
        if not enabled:
            results.append({"id": aid, "title": addon["title"], "enabled": False, "status": "disabled"})
            continue

        if check_only:
            results.append({
                "id": aid,
                "title": addon["title"],
                "enabled": True,
                "status": "would_apply",
                "source_tier": addon["source_tier"],
            })
            continue

        cfg_path = root / "openclaw.json"
        snap = cfg_path.read_bytes() if cfg_path.is_file() else None
        try:
            sync_skill_to_workspace(root, addon)

            if addon.get("plugin_dir") and addon.get("skill_dir"):
                p_dir = (Path(addon["skill_dir"]) / addon["plugin_dir"]).resolve()
                if p_dir.is_relative_to(Path(addon["skill_dir"]).resolve()) and p_dir.is_dir():
                    register_openclaw_plugin_dir(root, p_dir, node_bin=node_bin, cli_entry=cli_entry)

            rule_txt = addon.get("agents_md_rule") or ""
            if not rule_txt and addon.get("agents_md_file") and addon.get("skill_dir"):
                rf = (Path(addon["skill_dir"]) / addon["agents_md_file"]).resolve()
                if rf.is_relative_to(Path(addon["skill_dir"]).resolve()) and rf.is_file():
                    rule_txt = rf.read_text(encoding="utf-8")
            if rule_txt:
                inject_agents_md_block(root, aid, rule_txt)

            script_res = run_custom_addon_script(addon, root, zalo_pkg_dir, node_bin, cli_entry, check_only=False)
            if not script_res.get("ok"):
                state_doc["installed"][aid] = {
                    "status": "failed_isolated",
                    "error": script_res.get("error", ""),
                    "updatedAt": now_iso,
                }
                results.append({
                    "id": aid,
                    "title": addon["title"],
                    "enabled": True,
                    "status": "failed_isolated",
                    "error": script_res.get("error", ""),
                })
                continue

            state_doc["installed"][aid] = {
                "status": "applied",
                "version": addon.get("version", "1.0.0"),
                "source_tier": addon["source_tier"],
                "updatedAt": now_iso,
            }
            results.append({
                "id": aid,
                "title": addon["title"],
                "enabled": True,
                "status": "applied",
                "source_tier": addon["source_tier"],
            })
        except Exception as exc:
            if snap is not None and cfg_path.is_file():
                cfg_path.write_bytes(snap)
            err_msg = str(exc)[:300]
            state_doc["installed"][aid] = {
                "status": "failed_isolated",
                "error": err_msg,
                "updatedAt": now_iso,
            }
            results.append({
                "id": aid,
                "title": addon["title"],
                "enabled": True,
                "status": "failed_isolated",
                "error": err_msg,
            })

    if not check_only:
        state_doc["lastAppliedAt"] = now_iso
        write_json_atomic(root / "state" / "zalo-addons-state.json", state_doc)

    return {
        "ok": True,
        "openclaw_root": str(root),
        "zalouser_package_dir": str(zalo_pkg_dir) if zalo_pkg_dir else None,
        "suite": suite_deploy_info,
        "addon_count": len(results),
        "applied_count": sum(1 for r in results if r["status"] in ("applied", "would_apply")),
        "addons": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Universal Skill-Driven Zalo User Addon Loader")
    parser.add_argument("--root", default="", help="OpenClaw state directory")
    parser.add_argument("--home", default="", help="Override user home directory")
    parser.add_argument("--plugin-source", default="", help="Path to @openclaw/zalouser package or entry")
    parser.add_argument("--node", default="", help="Path to node executable")
    parser.add_argument("--cli-entry", default="", help="Path to openclaw.mjs")
    parser.add_argument("--skills-source", action="append", default=[], help="Extra skills directory to scan")
    parser.add_argument("--list", action="store_true", help="List discovered Zalo skill addons and status")
    parser.add_argument("--check", action="store_true", help="Dry-run addon discovery without modifying files")
    parser.add_argument("--apply", action="store_true", help="Apply all enabled Zalo skill addons")
    parser.add_argument("--enable", action="append", default=[], help="Enable specific addon ID(s)")
    parser.add_argument("--disable", action="append", default=[], help="Disable specific addon ID(s)")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args()

    custom_home = bool(args.home.strip())
    home = resolve_home(args.home or None)
    emtroly_state = resolve_emtroly_state_dir(home, custom_home=custom_home)
    root = resolve_openclaw_root(args.root or None, home)
    node_bin, cli_entry = resolve_runtime_binaries(root, args.node, args.cli_entry)
    zalo_pkg = discover_zalouser_package_dir(root, args.plugin_source)
    extra_dirs = [Path(p).expanduser().resolve() for p in args.skills_source if p and Path(p).expanduser().is_dir()]

    if args.enable or args.disable:
        state_doc = load_addons_state(root)
        for aid in args.enable:
            if SAFE_ID_RE.match(aid.strip()):
                state_doc["overrides"][aid.strip()] = True
        for aid in args.disable:
            if SAFE_ID_RE.match(aid.strip()):
                state_doc["overrides"][aid.strip()] = False
        write_json_atomic(root / "state" / "zalo-addons-state.json", state_doc)

    if args.list and not (args.apply or args.check):
        addons = discover_skill_addons(root, emtroly_state, extra_skills_dirs=extra_dirs)
        state_doc = load_addons_state(root)
        rows = [
            {
                "id": a["id"],
                "title": a["title"],
                "enabled": is_addon_enabled(a, state_doc),
                "default_enabled": a["default_enabled"],
                "suite_feature": a["suite_feature"],
                "source_tier": a["source_tier"],
                "installed": (state_doc.get("installed") or {}).get(a["id"]),
            }
            for a in addons
        ]
        payload = {"ok": True, "openclaw_root": str(root), "addons": rows}
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            for r in rows:
                mark = "[ON]" if r["enabled"] else "[OFF]"
                print(f"{mark} {r['id']} — {r['title']} ({r['source_tier']})")
        return 0

    summary = apply_all_addons(
        root=root,
        emtroly_state=emtroly_state,
        zalo_pkg_dir=zalo_pkg,
        node_bin=node_bin,
        cli_entry=cli_entry,
        extra_skills_dirs=extra_dirs,
        check_only=bool(args.check and not args.apply),
    )
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(
            f"[Zalo Addons] Đã kích hoạt {summary['applied_count']}/{summary['addon_count']} tính năng mở rộng Zalo tại {root}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
