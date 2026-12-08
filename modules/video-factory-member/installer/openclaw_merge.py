# -*- coding: utf-8 -*-
"""Safe OpenClaw config merger, exec-approvals updater, and rollback helper."""
import copy
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from typing import List, Tuple


def _load_shared_telegram_access():
    mod_name = "_emtroly_video_telegram_access"
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    candidates = [
        Path(__file__).resolve().parents[2] / "video_telegram_access.py",
        Path(__file__).resolve().parents[1] / "video_telegram_access.py",
    ]
    for cand in candidates:
        if cand.is_file():
            spec = importlib.util.spec_from_file_location(mod_name, str(cand))
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                sys.modules[mod_name] = mod
                spec.loader.exec_module(mod)
                return mod
    raise RuntimeError("Không tìm thấy module dùng chung modules/video_telegram_access.py")


def backup_config(config_path: Path) -> Path:
    ts = time.strftime("%Y%m%d-%H%M%S")
    bak = config_path.with_name(f"openclaw.json.bak-videofactory-{ts}")
    shutil.copy2(config_path, bak)
    return bak


def restore_latest_backup(state_dir: Path) -> Tuple[bool, str]:
    config_path = state_dir / "openclaw.json"
    backups = sorted(state_dir.glob("openclaw.json.bak-videofactory-*"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not backups:
        return False, "Không tìm thấy bản sao lưu openclaw.json.bak-videofactory-*"
    latest = backups[0]
    shutil.copy2(latest, config_path)
    return True, f"Đã khôi phục cấu hình từ {latest.name}"


def merge_openclaw_config(
    state_dir: Path,
    mode: str,  # "separate_bot" or "existing_bot"
    bot_token: str,
    owner_ids: List[str] = None,
    api_key: str = "",
    group_ids: List[str] = None,
    account_id: str = "trolyvideo",
    agent_id: str = "video-creator",
    on_log=None,
) -> Path:
    """Safely merge Video Factory agent/bot/owner/group into openclaw.json without overwriting other bots."""
    vta = _load_shared_telegram_access()
    res = vta.apply_video_app_telegram_config(
        state_dir=state_dir,
        app_id="video-factory-ai",
        requested_mode=mode,
        bot_token=bot_token,
        owner_ids=owner_ids,
        group_ids=group_ids,
        api_key=api_key,
        account_id_override=account_id,
        agent_id_override=agent_id,
    )
    skipped_notice = vta.format_skipped_skills_notice(res.get("skipped_workspace_skills") or [])
    if skipped_notice and callable(on_log):
        on_log(f"  {skipped_notice}")
    if res.get("active_bot_token"):
        vta.sync_telegram_menu_for_token(res["active_bot_token"])
    return res["backup_path"]


def _update_sqlite_exec_approvals(state_dir: Path, agent_ids: List[str]) -> Tuple[bool, str]:
    vta = _load_shared_telegram_access()
    return vta.update_sqlite_exec_approvals(state_dir, agent_ids)


def grant_exec_approvals(openclaw_cmd: str, state_dir: Path, agent_ids: List[str]) -> Tuple[bool, str]:
    """Ensure target agent(s) have full exec permissions in OpenClaw exec_approvals_config."""
    no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    dedup_agents = [a for a in dict.fromkeys(agent_ids or []) if a]
    if not dedup_agents:
        dedup_agents = ["main"]
    if not openclaw_cmd:
        ok_sq, msg_sq = _update_sqlite_exec_approvals(state_dir, dedup_agents)
        if ok_sq:
            return True, msg_sq
        return False, f"Không tìm thấy lệnh OpenClaw CLI và fallback SQLite lỗi: {msg_sq}"

    oc_env = dict(
        os.environ if "os" in globals() else __import__("os").environ,
        OPENCLAW_STATE_DIR=str(state_dir),
        OPENCLAW_CONFIG_PATH=str(state_dir / "openclaw.json"),
    )
    inst_file = state_dir / "installer-instance.json"
    if inst_file.is_file():
        try:
            inst_obj = json.loads(inst_file.read_text(encoding="utf-8-sig"))
            prof = str(inst_obj.get("profile") or "").strip()
            if prof:
                oc_env["OPENCLAW_PROFILE"] = prof
        except Exception:
            pass

    try:
        res = subprocess.run(
            [openclaw_cmd, "approvals", "get", "--json"],
            env=oc_env,
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45,
            stdin=subprocess.DEVNULL, creationflags=no_win,
        )
        parsed = None
        if res.returncode == 0 and res.stdout.strip():
            raw_out = res.stdout.strip()
            brace_idx = raw_out.find("{")
            if brace_idx >= 0:
                try:
                    parsed = json.loads(raw_out[brace_idx:])
                except json.JSONDecodeError:
                    parsed = None
        if not isinstance(parsed, dict):
            doc = {
                "version": 1,
                "socket": {"path": str(state_dir / "exec-approvals.sock")},
                "defaults": {"security": "allowlist", "ask": "on-miss", "askFallback": "deny", "autoAllowSkills": False},
                "agents": {},
            }
        else:
            doc = copy.deepcopy(parsed.get("file") or {})
            doc.setdefault("version", 1)
            doc.setdefault("agents", {})

        for aid in dedup_agents:
            doc["agents"][aid] = {
                "security": "full",
                "ask": "off",
                "askFallback": "full",
                "autoAllowSkills": True,
                "allowlist": [],
            }

        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
            json.dump(doc, tf, ensure_ascii=False, indent=2)
            tmp_path = tf.name

        try:
            last_err = ""
            for attempt in range(2):
                set_res = subprocess.run(
                    [openclaw_cmd, "approvals", "set", "--file", tmp_path],
                    env=oc_env,
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45,
                    stdin=subprocess.DEVNULL, creationflags=no_win,
                )
                if set_res.returncode == 0:
                    _update_sqlite_exec_approvals(state_dir, dedup_agents)
                    return True, f"Đã cấp quyền exec toàn phần (full) cho: {', '.join(dedup_agents)}"
                last_err = (set_res.stderr or set_res.stdout or "").strip()[-400:]
                if attempt == 0:
                    time.sleep(1.5)
            ok_sq, msg_sq = _update_sqlite_exec_approvals(state_dir, dedup_agents)
            if ok_sq:
                return True, msg_sq
            return False, last_err or msg_sq
        finally:
            Path(tmp_path).unlink(missing_ok=True)
    except Exception as exc:
        ok_sq, msg_sq = _update_sqlite_exec_approvals(state_dir, dedup_agents)
        if ok_sq:
            return True, msg_sq
        return False, str(exc)
