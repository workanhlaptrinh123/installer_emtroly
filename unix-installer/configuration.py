"""Build an isolated OpenClaw configuration without embedding provider secrets."""

from pathlib import Path, PurePosixPath


def create_config(settings, root, port):
    raw_root = str(root)
    is_win_drive = len(raw_root) >= 2 and raw_root[1] == ":"
    norm_posix = raw_root.replace("\\", "/") if not is_win_drive else raw_root
    is_posix_abs = norm_posix.startswith("/")
    root_path = PurePosixPath(norm_posix) if is_posix_abs else Path(root)
    if (not is_posix_abs and not Path(root).is_absolute()) or not 1024 <= port <= 65000:
        raise ValueError("Invalid instance root or port")
    root = root_path
    owners = list(settings.get("owner_ids") or [])
    has_telegram = bool(str(settings.get("telegram_token") or "").strip())
    member = settings["member"]
    model = settings["model"]
    token_file = str(root / "telegram.token")
    secret_file = str(root / "member-provider.secret")
    execution = {"host": "gateway", "mode": "full", "strictInlineEval": False}
    group_ids = []
    raw_group = str(settings.get("group_id") or "").replace(";", ",").replace("\n", ",")
    for part in raw_group.split(","):
        gid = part.strip()
        if gid and gid.startswith("-") and gid[1:].isdigit() and not gid.startswith("-0") and gid not in group_ids:
            group_ids.append(gid)
    groups_cfg = {
        gid: {
            "groupPolicy": "allowlist",
            "allowFrom": ["*"],
            "requireMention": False,
            "tools": {"allow": ["*"]},
            "toolsBySender": {"*": {"alsoAllow": ["exec", "process"]}},
        }
        for gid in group_ids
    }
    non_owner_deny = [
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
    sender_map = {"*": {"deny": non_owner_deny}}
    for owner in owners:
        sender_map[f"id:{owner}"] = {}
        sender_map[f"channel:telegram:{owner}"] = {}
    main_tools = {"profile": "full", "exec": execution}
    if owners:
        main_tools["toolsBySender"] = sender_map
    elevated_cfg = {"enabled": True}
    if owners:
        elevated_cfg["allowFrom"] = {"telegram": list(owners)}
    doc = {
        "gateway": {"mode": "local", "bind": "loopback", "port": port,
                    "auth": {"mode": "token", "token": "emtroly"}},
        "secrets": {"providers": {"customer": {"source": "file", "path": secret_file, "mode": "singleValue"}}},
        "models": {"providers": {
            "customer": {"baseUrl": settings["base_url"],
                         "apiKey": {"source": "file", "provider": "customer", "id": "value"},
                         "api": "openai-completions", "models": [{"id": model, "name": model}]},
            "openai": {"baseUrl": settings["base_url"],
                       "apiKey": {"source": "file", "provider": "customer", "id": "value"},
                       "auth": "api-key", "api": "openai-completions",
                       "models": [{"id": "cx/gpt-image-2", "name": "Member image API"}]}}},
        "agents": {"defaults": {"workspace": str(root / "workspace"), "timeoutSeconds": 1200,
                                "model": {"primary": "customer/" + model},
                                "mediaModels": {"image": {"primary": "openai/cx/gpt-image-2", "timeoutMs": 300000}}},
                   "entries": {"main": {"name": settings["assistant_name"], "tools": main_tools}}},
        "tools": {"profile": "full", "fs": {"workspaceOnly": False}, "exec": execution,
                  "elevated": elevated_cfg},
    }
    if has_telegram:
        approval_targets = [{"channel": "telegram", "accountId": member, "to": owner} for owner in owners]
        doc["channels"] = {"telegram": {"enabled": True, "dmPolicy": "allowlist", "allowFrom": list(owners),
            "execApprovals": {"enabled": "auto", "approvers": list(owners), "target": "dm"},
            "groupPolicy": "allowlist", "defaultAccount": member,
            "commands": {"native": True, "nativeSkills": False}, "accounts": {member: {
                "enabled": True, "tokenFile": token_file, "dmPolicy": "allowlist", "allowFrom": owners,
                "execApprovals": {"enabled": "auto", "approvers": list(owners), "target": "dm"},
                "groupPolicy": "allowlist", "groupAllowFrom": owners,
                "groups": groups_cfg}}}}
        doc["bindings"] = [{"agentId": "main", "match": {"channel": "telegram", "accountId": member}}]
        doc["commands"] = {"ownerAllowFrom": ["telegram:" + owner for owner in owners]}
        doc["approvals"] = {
            "exec": {"enabled": True, "mode": "targets", "agentFilter": ["main"], "targets": list(approval_targets)},
            "plugin": {"enabled": True, "mode": "targets", "agentFilter": ["main"], "targets": list(approval_targets)},
        }
    return doc
