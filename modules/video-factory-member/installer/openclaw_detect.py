# -*- coding: utf-8 -*-
"""Auto-detect an existing OpenClaw installation on Windows."""
import json
import os
import re
import shutil
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional


@dataclass
class OpenClawEnv:
    found: bool = False
    openclaw_cmd: str = ""
    codex_cmd: str = ""
    state_dir: str = ""
    config_path: str = ""
    profile: str = ""
    existing_api_key: str = ""
    existing_owners: List[str] = field(default_factory=list)
    existing_groups: List[str] = field(default_factory=list)
    existing_agents: List[str] = field(default_factory=list)
    has_instance_ps1: bool = False
    startup_vbs: str = ""
    notes: List[str] = field(default_factory=list)


def _parse_openclaw_cmd(cmd_path: Path) -> dict:
    info = {}
    try:
        text = cmd_path.read_text(encoding="utf-8", errors="replace")
        for key in ("OPENCLAW_STATE_DIR", "OPENCLAW_CONFIG_PATH", "OPENCLAW_WORKSPACE_DIR", "OPENCLAW_PROFILE"):
            m = re.search(rf'set\s+"{key}=([^"]+)"', text, re.IGNORECASE)
            if m:
                info[key] = m.group(1).strip()
    except OSError:
        pass
    return info


def standalone_state_dir() -> Path:
    """Return the per-user standalone Video Factory state directory when OpenClaw is not installed yet."""
    override = os.environ.get("EMTROLY_VIDEO_STANDALONE_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app) if local_app else (Path(os.environ.get("USERPROFILE", str(Path.home()))) / "AppData" / "Local")
        return base / "EmTroLy" / "Apps" / "video-factory-ai"
    return Path.home() / ".local" / "share" / "installer_emtroly" / "apps" / "video-factory-ai"


def _read_env_key(env_file: Path, key_name: str) -> str:
    if not env_file.is_file():
        return ""
    try:
        for line in env_file.read_text(encoding="utf-8-sig", errors="ignore").splitlines():
            s = line.strip()
            if s.startswith(f"{key_name}="):
                return s.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def detect_openclaw() -> OpenClawEnv:
    env = OpenClawEnv()
    local_app = Path(os.environ.get("LOCALAPPDATA", ""))
    user_home = Path(os.environ.get("USERPROFILE", str(Path.home())))

    # 1. Locate openclaw.cmd / openclaw shim
    appdata_roaming = Path(os.environ.get("APPDATA", ""))
    oc_candidates = [
        local_app / "OpenClaw" / "bin" / "openclaw.cmd",
        appdata_roaming / "npm" / "openclaw.cmd",
        user_home / ".local" / "bin" / "openclaw",
        *sorted((user_home / ".local" / "bin").glob("openclaw-member-*")),
        Path("/opt/homebrew/bin/openclaw"),
        Path("/usr/local/bin/openclaw"),
        Path(shutil.which("openclaw") or ""),
    ]
    for c in oc_candidates:
        if c and str(c) and c.is_file():
            env.openclaw_cmd = str(c)
            break

    # 2. Locate codex.cmd
    cx_candidates = [
        local_app / "OpenClaw" / "bin" / "codex.cmd",
        local_app / "EmTroLy" / "Codex" / "bin" / "codex.cmd",
        Path(shutil.which("codex") or ""),
    ]
    for c in cx_candidates:
        if c and str(c) and c.is_file():
            env.codex_cmd = str(c)
            break

    # 3. Resolve state_dir and config_path (explicit env overrides stale shim values)
    parsed = _parse_openclaw_cmd(Path(env.openclaw_cmd)) if env.openclaw_cmd else {}
    explicit_sd = os.environ.get("OPENCLAW_STATE_DIR", "").strip()
    explicit_cfg = os.environ.get("OPENCLAW_CONFIG_PATH", "").strip()
    state_dir = explicit_sd or parsed.get("OPENCLAW_STATE_DIR") or ""
    config_path = explicit_cfg or ("" if explicit_sd else (parsed.get("OPENCLAW_CONFIG_PATH") or ""))
    env.profile = parsed.get("OPENCLAW_PROFILE", "")

    if not config_path or not Path(config_path).is_file():
        config_path = ""
        cand_dirs = [Path(state_dir) if state_dir else None, user_home / "openclaw"]
        cand_dirs.extend(sorted(user_home.glob(".openclaw-member-*")))
        cand_dirs.append(user_home / ".openclaw")
        for cand_dir in cand_dirs:
            if cand_dir and (cand_dir / "openclaw.json").is_file() and not (cand_dir / ".emtroly-installing.json").is_file():
                state_dir = str(cand_dir)
                config_path = str(cand_dir / "openclaw.json")
                break

    if config_path and Path(config_path).is_file() and not (Path(config_path).parent / ".emtroly-installing.json").is_file():
        env.found = True
        env.state_dir = state_dir or str(Path(config_path).parent)
        env.config_path = config_path
        sd = Path(env.state_dir)
        env.has_instance_ps1 = (sd / "openclaw-instance.ps1").is_file()

        # Ensure openclaw_cmd targets the active state_dir when shim is missing or points elsewhere
        shim_sd = parsed.get("OPENCLAW_STATE_DIR", "").strip()
        shim_mismatch = False
        if shim_sd:
            try:
                shim_mismatch = Path(shim_sd).resolve() != sd.resolve()
            except OSError:
                shim_mismatch = shim_sd.lower() != str(sd).lower()
        if not env.openclaw_cmd or shim_mismatch:
            inst_file = sd / "installer-instance.json"
            node_bin = ""
            cli_entry = ""
            inst_profile = env.profile
            if inst_file.is_file():
                try:
                    inst_data = json.loads(inst_file.read_text(encoding="utf-8-sig"))
                    node_bin = str(inst_data.get("node") or "").strip()
                    cli_entry = str(inst_data.get("cli_entry") or "").strip()
                    inst_profile = str(inst_data.get("profile") or inst_profile or "").strip()
                except Exception:
                    pass
            if not node_bin or not Path(node_bin).is_file():
                node_bin = (shutil.which("node.exe") if os.name == "nt" else None) or shutil.which("node") or ""
            if not cli_entry or not Path(cli_entry).is_file():
                rt_candidates = sorted((sd / "runtime").glob("*/node_modules/openclaw/openclaw.mjs"))
                if not rt_candidates:
                    rt_candidates = sorted((sd / "runtime").glob("**/node_modules/openclaw/openclaw.mjs"))
                if rt_candidates:
                    cli_entry = str(rt_candidates[-1])
            if node_bin and Path(node_bin).is_file() and cli_entry and Path(cli_entry).is_file():
                try:
                    helper_bin = sd / "bin"
                    helper_bin.mkdir(parents=True, exist_ok=True)
                    if os.name == "nt":
                        wrapper = helper_bin / "openclaw-vf-cli.cmd"
                        prof_line = f'set "OPENCLAW_PROFILE={inst_profile}"\r\n' if inst_profile else ""
                        body = (
                            "@echo off\r\n"
                            '"%SystemRoot%\\System32\\chcp.com" 65001 >nul\r\n'
                            "setlocal DisableDelayedExpansion\r\n"
                            f'set "HOME={user_home}"\r\n'
                            f'set "OPENCLAW_STATE_DIR={sd}"\r\n'
                            f'set "OPENCLAW_CONFIG_PATH={sd / "openclaw.json"}"\r\n'
                            f'set "OPENCLAW_WORKSPACE_DIR={sd / "workspace"}"\r\n'
                            f"{prof_line}"
                            f'"{node_bin}" "{cli_entry}" %*\r\n'
                            "exit /b %errorlevel%\r\n"
                        )
                        wrapper.write_text(body, encoding="utf-8")
                    else:
                        import shlex
                        wrapper = helper_bin / "openclaw-vf-cli"
                        prof_line = f"export OPENCLAW_PROFILE={shlex.quote(inst_profile)}\n" if inst_profile else ""
                        body = (
                            "#!/bin/sh\n"
                            f"export HOME={shlex.quote(str(user_home))}\n"
                            f"export OPENCLAW_STATE_DIR={shlex.quote(str(sd))}\n"
                            f"export OPENCLAW_CONFIG_PATH={shlex.quote(str(sd / 'openclaw.json'))}\n"
                            f"export OPENCLAW_WORKSPACE_DIR={shlex.quote(str(sd / 'workspace'))}\n"
                            f"{prof_line}"
                            f"exec {shlex.quote(node_bin)} {shlex.quote(cli_entry)} \"$@\"\n"
                        )
                        wrapper.write_text(body, encoding="utf-8", newline="\n")
                        wrapper.chmod(0o755)
                    env.openclaw_cmd = str(wrapper)
                    if inst_profile:
                        env.profile = inst_profile
                except OSError:
                    pass

        # Startup VBS
        appdata = Path(os.environ.get("APPDATA", ""))
        startup_dir = appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        if env.profile and (startup_dir / f"OpenClaw-{env.profile}.vbs").is_file():
            env.startup_vbs = str(startup_dir / f"OpenClaw-{env.profile}.vbs")
        elif startup_dir.is_dir():
            for f in startup_dir.glob("OpenClaw-*.vbs"):
                env.startup_vbs = str(f)
                break

        # Existing secret
        sec = sd / "member-provider.secret"
        if sec.is_file():
            try:
                env.existing_api_key = sec.read_text(encoding="utf-8-sig").strip()
            except OSError:
                pass
        if not env.existing_api_key:
            env.existing_api_key = os.environ.get("TOKEN_CODEX_API_KEY", "").strip()

        # Parse openclaw.json for owners & agents
        try:
            cfg = json.loads(Path(config_path).read_text(encoding="utf-8-sig"))
            owners = set()
            groups = set()
            for item in (cfg.get("commands") or {}).get("ownerAllowFrom") or []:
                s = str(item)
                if s.startswith("telegram:"):
                    owners.add(s.split(":", 1)[1])
            telegram_cfg = (cfg.get("channels") or {}).get("telegram") or {}
            for item in telegram_cfg.get("allowFrom") or []:
                owners.add(str(item))
            for account in (telegram_cfg.get("accounts") or {}).values():
                if not isinstance(account, dict):
                    continue
                for grp_key in (account.get("groups") or {}).keys():
                    if re.fullmatch(r"-[1-9][0-9]*", str(grp_key).strip()):
                        groups.add(str(grp_key).strip())
                for item in account.get("groupAllowFrom") or []:
                    if re.fullmatch(r"-[1-9][0-9]*", str(item).strip()):
                        groups.add(str(item).strip())
            env.existing_owners = sorted(o for o in owners if o and o != "*")
            env.existing_groups = sorted(groups)

            entries = (cfg.get("agents") or {}).get("entries") or {}
            env.existing_agents = list(entries.keys())
        except Exception as exc:
            env.notes.append(f"Không đọc được JSON đầy đủ: {exc}")
    else:
        # Standalone mode when Em Trợ Lý (OpenClaw) is not installed yet:
        # Never pollute %USERPROFILE%\openclaw before Em Trợ Lý itself is installed.
        raw_sd = os.environ.get("OPENCLAW_STATE_DIR", "").strip()
        default_oc_dir = (user_home / "openclaw").resolve()
        if raw_sd and Path(raw_sd).expanduser().resolve() != default_oc_dir:
            sd = Path(raw_sd).expanduser().resolve()
        else:
            sd = standalone_state_dir()
        env.found = False
        env.state_dir = str(sd)
        env.config_path = ""

        sec = sd / "member-provider.secret"
        if sec.is_file():
            try:
                env.existing_api_key = sec.read_text(encoding="utf-8-sig").strip()
            except OSError:
                pass
        if not env.existing_api_key:
            env.existing_api_key = (
                _read_env_key(sd / "video-factory" / ".env", "TOKEN_CODEX_API_KEY")
                or _read_env_key(sd / ".env", "TOKEN_CODEX_API_KEY")
                or os.environ.get("TOKEN_CODEX_API_KEY", "").strip()
            )
        tg_meta_path = sd / "video-factory" / "config" / "telegram.json"
        if tg_meta_path.is_file():
            try:
                tg_meta = json.loads(tg_meta_path.read_text(encoding="utf-8-sig"))
                if isinstance(tg_meta, dict):
                    env.existing_owners = [str(x).strip() for x in (tg_meta.get("owner_ids") or []) if str(x).strip()]
                    env.existing_groups = [str(x).strip() for x in (tg_meta.get("group_ids") or []) if str(x).strip()]
            except Exception:
                pass

    return env


def verify_telegram_token(token: str) -> dict:
    token = token.strip()
    if not token:
        return {"ok": False, "error": "Token trống"}
    try:
        url = f"https://api.telegram.org/bot{token}/getMe"
        req = urllib.request.Request(url, headers={"User-Agent": "OpenClawVideoInstaller/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("ok") and data.get("result"):
            r = data["result"]
            return {"ok": True, "username": r.get("username", ""), "first_name": r.get("first_name", ""), "id": r.get("id")}
        return {"ok": False, "error": str(data)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def verify_api_key(api_key: str, base_url: str = "https://codex.anhlaptrinh.vn/v1") -> dict:
    key = (api_key or "").strip()
    if not key:
        return {"ok": False, "error": "Vui lòng nhập API Key"}
    try:
        url = base_url.rstrip("/") + "/models"
        req = urllib.request.Request(
            url,
            headers={"Authorization": f"Bearer {key}", "User-Agent": "OpenClawVideoInstaller/1.0"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        models = [m.get("id") for m in (data.get("data") or []) if isinstance(m, dict)]
        return {"ok": True, "count": len(models), "models": models[:5]}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def detect_installed_modules(state_dir: str) -> dict:
    """Check which of the 4 modules are already installed on this machine."""
    status = {"video": False, "google": False, "facebook": False, "youtube": False, "social_cfg": {}}
    if not state_dir:
        return status
    sd = Path(state_dir)
    vf = sd / "video-factory"
    venv_py = vf / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if (vf / "make_reel.py").is_file() and venv_py.is_file():
        status["video"] = True
    soc_file = vf / "social_config.json"
    if soc_file.is_file():
        try:
            cfg = json.loads(soc_file.read_text(encoding="utf-8-sig"))
            status["social_cfg"] = cfg
            gs = cfg.get("google_sheet") or {}
            if (gs.get("sheet_id") or "").strip() or (vf / "secrets" / "googlesheetcn.json").is_file():
                status["google"] = True
            fb = cfg.get("facebook") or {}
            if fb.get("enabled") and (fb.get("page_id") or "").strip():
                status["facebook"] = True
            yt = cfg.get("youtube") or {}
            if yt.get("enabled") and ((yt.get("client_id") or "").strip() or (yt.get("channel_url") or "").strip()):
                status["youtube"] = True
        except Exception:
            pass
    return status
