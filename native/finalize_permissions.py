#!/usr/bin/env python3
"""Synchronize full 5-layer Owner & Co-Owner permissions across Telegram and Zalo Personal."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re


def _parse_id_tokens(raw_values: list[str]) -> tuple[list[str], list[str]]:
    tg_ids: list[str] = []
    zalo_ids: list[str] = []
    for raw in raw_values:
        for part in re.split(r"[,;\s]+", str(raw or "")):
            tok = part.strip()
            if not tok:
                continue
            low = tok.lower()
            if low.startswith(("zalouser:", "zalo:")):
                cand = tok.split(":", 1)[1].strip()
                if re.fullmatch(r"[1-9][0-9]*", cand) and cand not in zalo_ids:
                    zalo_ids.append(cand)
            elif low.startswith(("telegram:", "tg:", "id:")):
                cand = tok.split(":", 1)[1].strip()
                if re.fullmatch(r"[1-9][0-9]*", cand) and cand not in tg_ids:
                    tg_ids.append(cand)
            elif re.fullmatch(r"[1-9][0-9]*", tok) and tok not in tg_ids:
                tg_ids.append(tok)
    return tg_ids, zalo_ids


def _append_unique(items: list, value: str) -> None:
    if value not in items:
        items.append(value)


def sync_full_owner_permissions(
    data: dict,
    telegram_owners: list[str],
    zalo_owners: list[str] | None = None,
    *,
    merge_existing: bool = False,
    telegram_account: str | None = None,
    zalo_account: str = "default",
) -> dict:
    tg_ids = list(dict.fromkeys(str(x).strip() for x in telegram_owners if re.fullmatch(r"[1-9][0-9]*", str(x).strip())))
    z_ids = list(dict.fromkeys(str(x).strip() for x in (zalo_owners or []) if re.fullmatch(r"[1-9][0-9]*", str(x).strip())))

    commands = data.setdefault("commands", {})
    existing_owner_allow = commands.get("ownerAllowFrom") if isinstance(commands.get("ownerAllowFrom"), list) else []
    other_owner_entries: list[str] = []
    for entry in existing_owner_allow:
        text = str(entry or "").strip()
        if not text:
            continue
        m_tg = re.fullmatch(r"(?:telegram:)?([1-9][0-9]*)", text)
        m_zu = re.fullmatch(r"zalouser:([1-9][0-9]*)", text)
        if m_tg:
            if merge_existing and m_tg.group(1) not in tg_ids:
                tg_ids.append(m_tg.group(1))
        elif m_zu:
            if m_zu.group(1) not in z_ids:
                z_ids.append(m_zu.group(1))
        elif text != "*" and text not in other_owner_entries:
            other_owner_entries.append(text)

    # Layer 1: commands['ownerAllowFrom'] (Telegram + Zalo Personal)
    commands['ownerAllowFrom'] = (
        [f"telegram:{o}" for o in tg_ids]
        + [f"zalouser:{z}" for z in z_ids]
        + other_owner_entries
    )

    # Layer 2 & 5a: Channel/account allowlists & Telegram execApprovals
    channels = data.get("channels") if isinstance(data.get("channels"), dict) else ({} if not z_ids else data.setdefault("channels", {}))
    tg_chan = channels.get("telegram")
    resolved_tg_account: str | None = telegram_account
    if isinstance(tg_chan, dict):
        accounts = tg_chan.get("accounts") if isinstance(tg_chan.get("accounts"), dict) else {}
        if not resolved_tg_account:
            default_acc = tg_chan.get("defaultAccount")
            if isinstance(default_acc, str) and default_acc in accounts:
                resolved_tg_account = default_acc
            elif len(accounts) == 1:
                resolved_tg_account = next(iter(accounts))

        if tg_ids:
            top_allow = tg_chan.setdefault("allowFrom", [])
            if isinstance(top_allow, list):
                if merge_existing:
                    for o in tg_ids:
                        _append_unique(top_allow, o)
                else:
                    tg_chan["allowFrom"] = list(tg_ids)
            top_exec_app = tg_chan.setdefault("execApprovals", {})
            if isinstance(top_exec_app, dict):
                top_exec_app.setdefault("enabled", "auto")
                top_exec_app.setdefault("target", "dm")
                if merge_existing and isinstance(top_exec_app.get("approvers"), list):
                    for o in tg_ids:
                        _append_unique(top_exec_app["approvers"], o)
                else:
                    top_exec_app["approvers"] = list(tg_ids)

            if resolved_tg_account and isinstance(accounts.get(resolved_tg_account), dict):
                acc = accounts[resolved_tg_account]
                acc_allow = acc.setdefault("allowFrom", [])
                if isinstance(acc_allow, list):
                    if merge_existing:
                        for o in tg_ids:
                            _append_unique(acc_allow, o)
                    else:
                        acc["allowFrom"] = list(tg_ids)
                acc_exec_app = acc.setdefault("execApprovals", {})
                if isinstance(acc_exec_app, dict):
                    acc_exec_app.setdefault("enabled", "auto")
                    acc_exec_app.setdefault("target", "dm")
                    if merge_existing and isinstance(acc_exec_app.get("approvers"), list):
                        for o in tg_ids:
                            _append_unique(acc_exec_app["approvers"], o)
                    else:
                        acc_exec_app["approvers"] = list(tg_ids)
                grp_allow = acc.get("groupAllowFrom")
                if isinstance(grp_allow, list) and "*" not in grp_allow:
                    if merge_existing:
                        for o in tg_ids:
                            _append_unique(grp_allow, o)
                    elif all(re.fullmatch(r"[1-9][0-9]*", str(x)) for x in grp_allow):
                        acc["groupAllowFrom"] = list(tg_ids)

    if z_ids:
        zu_chan = channels.setdefault("zalouser", {"enabled": True})
        if isinstance(zu_chan, dict):
            zu_allow = zu_chan.setdefault("allowFrom", [])
            if isinstance(zu_allow, list):
                for z in z_ids:
                    _append_unique(zu_allow, z)
            zu_accounts = zu_chan.get("accounts")
            if isinstance(zu_accounts, dict) and isinstance(zu_accounts.get(zalo_account), dict):
                zu_acc_allow = zu_accounts[zalo_account].setdefault("allowFrom", [])
                if isinstance(zu_acc_allow, list):
                    for z in z_ids:
                        _append_unique(zu_acc_allow, z)

    # Layer 4: Global tools (profile=full, fs.workspaceOnly=False, exec=gateway/full, elevated=telegram+zalouser)
    tools_root = data.setdefault("tools", {})
    tools_root["profile"] = "full"
    tools_root.setdefault("fs", {})["workspaceOnly"] = False
    tools_root.setdefault("exec", {}).update({"host": "gateway", "mode": "full", "strictInlineEval": False})
    elevated = tools_root.setdefault("elevated", {})
    elevated["enabled"] = True
    elev_allow = elevated.setdefault("allowFrom", {})
    if tg_ids or "telegram" in elev_allow:
        elev_allow["telegram"] = list(tg_ids)
    if z_ids:
        elev_allow["zalouser"] = list(z_ids)

    NON_OWNER_DENY = [
        "group:runtime",
        "group:fs",
        "group:memory",
        "group:ui",
        "group:automation",
        "group:messaging",
        "group:nodes",
        "group:agents",
        "group:plugins",
        "sessions_list",
        "sessions_history",
        "sessions_send",
        "sessions_spawn",
        "sessions_yield",
        "subagents",
        "skill_workshop",
    ]

    # Layer 3: Agent main tools & exact toolsBySender for ALL Telegram & Zalo owners
    main = data.setdefault("agents", {}).setdefault("entries", {}).setdefault("main", {})
    existing_sender_map = main.get("tools", {}).get("toolsBySender", {}) if isinstance(main.get("tools"), dict) else {}
    sender_map: dict = {}
    if isinstance(existing_sender_map, dict):
        active_ids = set(tg_ids) | set(z_ids)
        for k, v in existing_sender_map.items():
            if k == "*":
                if isinstance(v, dict) and "deny" in v and "alsoAllow" not in v:
                    sender_map["*"] = v
                continue
            if not merge_existing:
                m_id = re.fullmatch(r"id:([1-9][0-9]*)", str(k))
                m_ch_tg = re.fullmatch(r"channel:telegram:([1-9][0-9]*)", str(k))
                if (m_id and m_id.group(1) not in active_ids) or (m_ch_tg and m_ch_tg.group(1) not in set(tg_ids)):
                    continue
            sender_map[k] = v
    if active_owner_count := (len(tg_ids) + len(z_ids) + len([k for k in sender_map if k != "*"])):
        sender_map.setdefault("*", {"deny": list(NON_OWNER_DENY)})
        for owner in tg_ids:
            sender_map[f"id:{owner}"] = {}
            sender_map[f"channel:telegram:{owner}"] = {}
        for z_owner in z_ids:
            sender_map[f"id:{z_owner}"] = {}
            sender_map[f"channel:zalouser:{z_owner}"] = {}
        main["tools"] = {
            "profile": "full",
            "exec": {"host": "gateway", "mode": "full", "strictInlineEval": False},
            "toolsBySender": sender_map,
        }
    else:
        main["tools"] = {
            "profile": "full",
            "exec": {"host": "gateway", "mode": "full", "strictInlineEval": False},
        }

    # Layer 5b: Forwarded approvals (exec + plugin) for all Telegram owners
    if tg_ids and resolved_tg_account:
        approvals_root = data.setdefault("approvals", {})
        for kind in ("exec", "plugin"):
            pol = approvals_root.setdefault(kind, {})
            pol["enabled"] = True
            pol["mode"] = "targets"
            agent_filter = pol.setdefault("agentFilter", [])
            if "main" not in agent_filter:
                agent_filter.append("main")
            existing_targets = pol.get("targets") if isinstance(pol.get("targets"), list) else []
            non_tg_targets = [
                t for t in existing_targets
                if isinstance(t, dict) and t.get("channel") != "telegram"
            ]
            if merge_existing:
                kept_tg = [
                    t for t in existing_targets
                    if isinstance(t, dict) and t.get("channel") == "telegram"
                ]
                for o in tg_ids:
                    if not any(
                        str(t.get("to")) == o and t.get("accountId") == resolved_tg_account
                        for t in kept_tg
                    ):
                        kept_tg.append({"channel": "telegram", "accountId": resolved_tg_account, "to": o})
                pol["targets"] = non_tg_targets + kept_tg
            else:
                pol["targets"] = non_tg_targets + [
                    {"channel": "telegram", "accountId": resolved_tg_account, "to": o}
                    for o in tg_ids
                ]

    return data


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--config", required=True)
    p.add_argument("--owners", default="")
    p.add_argument("--zalo-owners", default="")
    p.add_argument("--account-id")
    p.add_argument("--zalo-account-id", default="default")
    p.add_argument("--merge", action="store_true")
    a = p.parse_args()
    path = Path(a.config)
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    tg_owners, inline_zalo = _parse_id_tokens([a.owners])
    extra_zalo_tg, extra_zalo = _parse_id_tokens([f"zalouser:{x}" for x in re.split(r"[,;\s]+", a.zalo_owners) if x.strip()])
    all_zalo = list(dict.fromkeys([*inline_zalo, *extra_zalo, *extra_zalo_tg]))
    sync_full_owner_permissions(
        data,
        tg_owners,
        all_zalo,
        merge_existing=a.merge,
        telegram_account=a.account_id,
        zalo_account=a.zalo_account_id,
    )
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("permissions=full owner_approvals=configured")


if __name__ == "__main__":
    main()
