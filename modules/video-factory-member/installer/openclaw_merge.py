# -*- coding: utf-8 -*-
"""Safe OpenClaw config merger, exec-approvals updater, and rollback helper."""
import contextlib
import copy
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path
from typing import List, Tuple


def _merge_unique(lst: list, items: List[str]) -> list:
    out = list(lst) if isinstance(lst, list) else []
    for x in items:
        if x and x not in out:
            out.append(x)
    return out


def _normalize_owner_ids(values: List[str]) -> list[str]:
    owners = []
    for value in values or []:
        owner = str(value).strip()
        if not owner:
            continue
        if not re.fullmatch(r"[1-9][0-9]*", owner):
            raise ValueError(f"Telegram Owner ID không hợp lệ: {owner}")
        if owner not in owners:
            owners.append(owner)
    if not owners:
        raise ValueError("Cần ít nhất một Telegram Owner ID.")
    return owners


def _apply_telegram_no_mention_groups(account: dict, group_ids: list[str]) -> None:
    """Apply no-mention (requireMention=False) + group tools to all declared Telegram groups."""
    existing_groups = account.get("groups")
    groups_cfg = dict(existing_groups) if isinstance(existing_groups, dict) else {}

    target_gids: list[str] = []
    for raw_gid in list(groups_cfg.keys()) + list(group_ids or []):
        gid = str(raw_gid).strip()
        if re.fullmatch(r"-[1-9][0-9]*", gid) and gid not in target_gids:
            target_gids.append(gid)

    for gid in target_gids:
        entry = dict(groups_cfg[gid]) if isinstance(groups_cfg.get(gid), dict) else {}
        entry["groupPolicy"] = "allowlist"
        entry["requireMention"] = False
        if not isinstance(entry.get("tools"), dict):
            entry["tools"] = {"allow": ["*"]}
        else:
            entry["tools"] = {**entry["tools"], "allow": _merge_unique(entry["tools"].get("allow"), ["*"])}
        tbs = dict(entry.get("toolsBySender")) if isinstance(entry.get("toolsBySender"), dict) else {}
        star = dict(tbs.get("*")) if isinstance(tbs.get("*"), dict) else {}
        star["alsoAllow"] = _merge_unique(star.get("alsoAllow"), ["exec", "process"])
        tbs["*"] = star
        entry["toolsBySender"] = tbs
        groups_cfg[gid] = entry

    if groups_cfg or target_gids:
        account["groups"] = groups_cfg


def _agent_objects(cfg: dict) -> list[dict]:
    agents = cfg.setdefault("agents", {})
    result = []
    entries = agents.get("entries")
    if isinstance(entries, dict):
        result.extend(value for value in entries.values() if isinstance(value, dict))
    listed = agents.get("list")
    if isinstance(listed, list):
        result.extend(value for value in listed if isinstance(value, dict))
    return result


def _apply_global_owner_access(cfg: dict, owner_ids: list[str], group_ids: list[str]) -> None:
    """Apply the configured Telegram owners to every OpenClaw agent/account."""
    owners = _normalize_owner_ids(owner_ids)
    telegram = cfg.setdefault("channels", {}).setdefault("telegram", {})
    telegram["allowFrom"] = list(owners)
    telegram_exec = telegram.setdefault("execApprovals", {"enabled": "auto", "target": "dm"})
    telegram_exec["approvers"] = list(owners)
    telegram_exec.setdefault("enabled", "auto")
    telegram_exec["target"] = "dm"

    commands = cfg.setdefault("commands", {})
    existing_non_tg_owners = [
        x for x in (commands.get("ownerAllowFrom") or [])
        if isinstance(x, str) and x != "*" and not x.startswith("telegram:") and not x.isdigit()
    ]
    commands["ownerAllowFrom"] = [f"telegram:{owner}" for owner in owners] + existing_non_tg_owners
    for retired_key in ("ownerDisplay", "ownerDisplaySecret"):
        commands.pop(retired_key, None)

    accounts = telegram.setdefault("accounts", {})
    for account in accounts.values():
        if not isinstance(account, dict):
            continue
        account["allowFrom"] = list(owners)
        account_exec = account.setdefault("execApprovals", {"enabled": "auto", "target": "dm"})
        account_exec["approvers"] = list(owners)
        account_exec.setdefault("enabled", "auto")
        account_exec["target"] = "dm"
        if group_ids:
            account["groupAllowFrom"] = list(group_ids)
        else:
            account.setdefault("groupAllowFrom", [])
        account["groupPolicy"] = "allowlist"
        _apply_telegram_no_mention_groups(account, group_ids)

    global_tools = cfg.setdefault("tools", {})
    elevated = global_tools.setdefault("elevated", {})
    elevated["enabled"] = True
    prev_allow_from = elevated.get("allowFrom") if isinstance(elevated.get("allowFrom"), dict) else {}
    elevated["allowFrom"] = {**prev_allow_from, "telegram": list(owners)}

    approvals = cfg.setdefault("approvals", {})
    account_ids = list(accounts.keys()) or ["default"]
    for section in ("exec", "plugin"):
        policy = approvals.get(section)
        if not isinstance(policy, dict):
            continue
        targets = policy.get("targets")
        if not isinstance(targets, list):
            targets = []
        targets = [item for item in targets if not (isinstance(item, dict) and item.get("channel") == "telegram")]
        targets.extend(
            {"channel": "telegram", "to": owner, "accountId": account_id}
            for account_id in account_ids
            for owner in owners
        )
        policy["targets"] = targets

    owner_sender_keys = {
        key
        for owner in owners
        for key in (f"channel:telegram:{owner}", f"id:{owner}")
    }
    for agent in _agent_objects(cfg):
        tools = agent.setdefault("tools", {})
        sender_map = tools.setdefault("toolsBySender", {})
        for key in list(sender_map):
            if re.fullmatch(r"(?:channel:telegram|id):[1-9][0-9]*", str(key)):
                sender_map.pop(key, None)
        for key in owner_sender_keys:
            sender_map[key] = {}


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
    owner_ids: List[str],
    api_key: str,
    group_ids: List[str] = None,
    account_id: str = "trolyvideo",
    agent_id: str = "video-creator",
) -> Path:
    """Safely merge Video Factory agent/bot into openclaw.json without breaking existing bots."""
    config_path = state_dir / "openclaw.json"
    bak = backup_config(config_path)
    cfg = json.loads(config_path.read_text(encoding="utf-8-sig"))

    # 1. Apply the configured owners to every OpenClaw app, agent, and account.
    normalized_owners = _normalize_owner_ids(owner_ids)
    normalized_groups = [str(value).strip() for value in (group_ids or []) if str(value).strip()]
    invalid_groups = [value for value in normalized_groups if not value.startswith("-") or not value[1:].isdigit()]
    if invalid_groups:
        raise ValueError("Telegram Group ID phải là số âm, ví dụ -1001234567890.")
    _apply_global_owner_access(cfg, normalized_owners, normalized_groups)

    # 2. Replace the provider secret atomically when a new key is supplied.
    secret_file = state_dir / "member-provider.secret"
    if api_key.strip():
        secret_file.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=secret_file.parent, delete=False) as tf:
            tf.write(api_key.strip() + "\n")
            tmp_secret = Path(tf.name)
        os.replace(tmp_secret, secret_file)

    # 2.5 Always ensure Telegram mediaMaxMb >= 50 even in existing_bot mode
    tg_root = (cfg.get("channels") or {}).get("telegram")
    if isinstance(tg_root, dict):
        tg_root["mediaMaxMb"] = max(int(tg_root.get("mediaMaxMb") or 0), 50)
        for acc in (tg_root.get("accounts") or {}).values():
            if isinstance(acc, dict):
                acc["mediaMaxMb"] = max(int(acc.get("mediaMaxMb") or 0), 50)

    # 3. Separate bot mode: add telegram account + video-creator agent + binding
    if mode == "separate_bot":
        group_ids = normalized_groups
        token_file = state_dir / "telegram-video.token"
        if bot_token.strip():
            token_file.write_text(bot_token.strip() + "\n", encoding="utf-8")
            try:
                token_file.chmod(0o600)
            except OSError:
                pass
        elif not token_file.is_file():
            raise ValueError("Chưa có Telegram Bot Token riêng để cập nhật.")

        tg = cfg.setdefault("channels", {}).setdefault("telegram", {})
        tg["enabled"] = True
        tg["mediaMaxMb"] = max(int(tg.get("mediaMaxMb") or 0), 50)
        tg["allowFrom"] = list(normalized_owners)
        ea = tg.setdefault("execApprovals", {"enabled": "auto", "approvers": [], "target": "dm"})
        ea["approvers"] = list(normalized_owners)

        accounts = tg.setdefault("accounts", {})
        existing_account = accounts.get(account_id) if isinstance(accounts.get(account_id), dict) else {}
        account_config = {
            "allowFrom": list(normalized_owners),
            "groupPolicy": "allowlist",
            "dmPolicy": "allowlist",
            "groupAllowFrom": group_ids,
            "groups": {},
            "tokenFile": str(token_file),
            "enabled": True,
            "mediaMaxMb": 50,
            "execApprovals": {
                "enabled": "auto",
                "approvers": list(normalized_owners),
                "target": "dm",
            },
        }
        _apply_telegram_no_mention_groups(account_config, group_ids)
        if not bot_token.strip() and existing_account:
            account_config["tokenFile"] = existing_account.get("tokenFile") or str(token_file)
        accounts[account_id] = account_config

        # Preserve main agent workspace explicitly before switching to multi-agent explicit ownership
        agents = cfg.setdefault("agents", {})
        agents["ownership"] = "explicit"
        defaults = agents.setdefault("defaults", {})
        main_ws = defaults.get("workspace") or str(state_dir / "workspace")
        defaults.setdefault("systemAgent", {"agentId": "main"})

        entries = agents.setdefault("entries", {})
        if "main" in entries and isinstance(entries["main"], dict):
            entries["main"].setdefault("workspace", main_ws)
        else:
            entries["main"] = {"workspace": main_ws}

        entries[agent_id] = {
            "name": "Trợ Lý Video",
            "workspace": str(state_dir / "workspace-video"),
            "tools": {
                "exec": {
                    "host": "gateway",
                    "mode": "full",
                    "strictInlineEval": False,
                },
                "toolsBySender": {
                    "*": {
                        "alsoAllow": ["exec", "process", "group:fs"]
                    }
                },
            },
        }

        # Binding
        bindings = cfg.setdefault("bindings", [])
        exists = any(
            (b.get("match") or {}).get("channel") == "telegram"
            and (b.get("match") or {}).get("accountId") == account_id
            for b in bindings
        )
        if not exists:
            bindings.append({
                "agentId": agent_id,
                "match": {"channel": "telegram", "accountId": account_id},
            })

        # Approvals targets & agentFilter
        approvals = cfg.setdefault("approvals", {})
        for section in ("exec", "plugin"):
            sec = approvals.get(section)
            if isinstance(sec, dict):
                af = sec.get("agentFilter")
                if isinstance(af, list) and agent_id not in af:
                    af.append(agent_id)
                targets = sec.get("targets")
                if isinstance(targets, list):
                    for oid in normalized_owners:
                        t_obj = {"channel": "telegram", "to": oid, "accountId": account_id}
                        if t_obj not in targets:
                            targets.append(t_obj)

    # The separate video agent is created above, so apply sender permissions
    # once more after its entry exists. This keeps global owners effective for
    # newly created and previously existing agents alike.
    _apply_global_owner_access(cfg, normalized_owners, normalized_groups)

    config_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    module_cfg = state_dir / "video-factory" / "config" / "telegram.json"
    module_cfg.parent.mkdir(parents=True, exist_ok=True)
    module_cfg.write_text(
        json.dumps(
            {
                "mode": mode,
                "account_id": account_id if mode == "separate_bot" else "",
                "owner_ids": normalized_owners,
                "group_ids": normalized_groups,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return bak


def _update_sqlite_exec_approvals(state_dir: Path, agent_ids: List[str]) -> Tuple[bool, str]:
    """Direct SQLite fallback for OpenClaw 2026.12+ when CLI approvals set hits Gateway state-lease contention."""
    db_path = state_dir / "state" / "openclaw.sqlite"
    if not db_path.is_file():
        return False, f"Không tìm thấy {db_path}"
    try:
        with contextlib.closing(sqlite3.connect(str(db_path), timeout=15)) as con:
            cols = {row[1] for row in con.execute("PRAGMA table_info(exec_approvals_config)").fetchall()}
            if not {"config_key", "raw_json"}.issubset(cols):
                return False, "Bảng exec_approvals_config chưa sẵn sàng trong openclaw.sqlite"
            row = con.execute("SELECT raw_json FROM exec_approvals_config WHERE config_key = 'current'").fetchone()
            existing = json.loads(row[0]) if row and row[0] else {"version": 1}
            doc = {
                "version": 1,
                "defaults": dict(
                    existing.get("defaults")
                    or {"security": "allowlist", "ask": "on-miss", "askFallback": "deny", "autoAllowSkills": False}
                ),
                "agents": dict(existing.get("agents") or {}),
            }
            if isinstance(existing.get("socket"), dict):
                doc["socket"] = dict(existing["socket"])
            else:
                doc["socket"] = {"path": str(state_dir / "exec-approvals.sock")}
            for aid in agent_ids:
                doc["agents"][aid] = {
                    "security": "full",
                    "ask": "off",
                    "askFallback": "full",
                    "autoAllowSkills": True,
                    "allowlist": [],
                }
            raw_out = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
            now_ms = int(time.time() * 1000)
            cur = con.execute(
                "UPDATE exec_approvals_config SET raw_json = ?, updated_at_ms = ? WHERE config_key = 'current'",
                (raw_out, now_ms),
            )
            if cur.rowcount == 0:
                con.execute(
                    "INSERT INTO exec_approvals_config (config_key, raw_json, updated_at_ms) VALUES ('current', ?, ?)",
                    (raw_out, now_ms),
                )
            con.commit()
        return True, f"Đã cập nhật trực tiếp quyền exec toàn phần (SQLite) cho: {', '.join(agent_ids)}"
    except Exception as exc:
        return False, str(exc)


def grant_exec_approvals(openclaw_cmd: str, state_dir: Path, agent_ids: List[str]) -> Tuple[bool, str]:
    """Ensure target agent(s) have full exec permissions in OpenClaw exec_approvals_config."""
    no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if not openclaw_cmd:
        ok_sq, msg_sq = _update_sqlite_exec_approvals(state_dir, agent_ids)
        if ok_sq:
            return True, msg_sq
        return False, f"Không tìm thấy lệnh OpenClaw CLI và fallback SQLite lỗi: {msg_sq}"

    oc_env = dict(
        os.environ,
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
            # Build baseline file if get failed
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

        for aid in agent_ids:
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
                    return True, f"Đã cấp quyền exec toàn phần (full) cho: {', '.join(agent_ids)}"
                last_err = (set_res.stderr or set_res.stdout or "").strip()[-400:]
                if attempt == 0:
                    time.sleep(1.5)
            ok_sq, msg_sq = _update_sqlite_exec_approvals(state_dir, agent_ids)
            if ok_sq:
                return True, msg_sq
            return False, last_err or msg_sq
        finally:
            Path(tmp_path).unlink(missing_ok=True)
    except Exception as exc:
        ok_sq, msg_sq = _update_sqlite_exec_approvals(state_dir, agent_ids)
        if ok_sq:
            return True, msg_sq
        return False, str(exc)
