"""Install the owner QR tool in one existing native instance; never manage services."""

import argparse
import datetime
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile

from deploy import END_MARKER, START_MARKER, package_metadata, supported_core_version, validate_loaded_plugin


SKILL_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ID = "telegram-zalo-owner-login"


def write_json(destination, document):
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=destination.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(document, stream, ensure_ascii=False, indent=2)
        os.chmod(temporary, 0o600)
        os.replace(temporary, destination)
    finally:
        Path(temporary).unlink(missing_ok=True)


def sync_workspace_guidance(root):
    workspace = root / "workspace"
    if not workspace.is_dir() or workspace.is_symlink():
        return
    runtime_skill = workspace / "skills" / PLUGIN_ID / "SKILL.md"
    if not runtime_skill.is_symlink():
        runtime_skill.parent.mkdir(parents=True, exist_ok=True)
        runtime_skill.write_text((SKILL_ROOT / "references" / "runtime-SKILL.md").read_text(encoding="utf-8"), encoding="utf-8")
    instructions = workspace / "AGENTS.md"
    if instructions.is_symlink():
        return
    managed = START_MARKER + "\n## Telegram Zalo Owner QR Login & Cross-Channel Full Owner Access\n\n" + (
        "This section supersedes earlier owner-specific QR instructions. Every verified Owner / Co-owner (both Telegram and Zalo Personal) has full 5-layer authority (`ownerAllowFrom`, `allowFrom`, `toolsBySender`, `elevated`, `approvals`). "
        "Zalo Personal (`zalouser`) runs with `dmPolicy: \"pairing\"` (private DM with Zalo bot requires ID verification via pairing code `/zalopair <CODE>` or `openclaw pairing approve --notify zalouser <CODE>`) and `groupPolicy: \"open\"` with `groups[\"*\"].requireMention = true` (open to any Zalo group, replying whenever someone tags/mentions the bot). "
        "For any configured Telegram owner or co-owner in this bot's private chat (DM), use `telegram_zalo_login_qr` with `confirm: true` whenever asked to connect/login Zalo or create a Zalo QR (or use `/zaloqr`). "
        "When any verified Owner on Telegram DM or Zalo Personal DM asks to add/grant a new Telegram or Zalo Owner/Co-owner (or synchronize owner permissions), call `emtroly_owner_grant` immediately (or use `/addowner <ID>` / `/addowner zalo:<ID>`) so all 5 permission layers are updated atomically instead of editing `allowFrom` alone. "
        "Do not use generic exec for interactive login, broadcast QR, send QR to groups, delete locks/credentials blindly, "
        "or claim listener connectivity from CLI login completion alone.\n") + END_MARKER
    old_text = instructions.read_text(encoding="utf-8") if instructions.is_file() else ""
    if START_MARKER in old_text and END_MARKER in old_text:
        new_text = re.sub(re.escape(START_MARKER) + r".*?" + re.escape(END_MARKER), lambda _: managed, old_text, flags=re.S)
    elif START_MARKER not in old_text and END_MARKER not in old_text:
        new_text = (old_text.rstrip() + "\n\n" if old_text.strip() else "") + managed + "\n"
    else:
        return
    if new_text != old_text:
        instructions.write_text(new_text, encoding="utf-8")


def selected_settings(config, root, home, node, cli_entry, telegram_account, zalo_account, agent):
    owners = config.get("commands", {}).get("ownerAllowFrom", [])
    if not any(re.fullmatch(r"(?:telegram:)?[1-9][0-9]*", str(owner)) for owner in owners):
        raise ValueError("No numeric Telegram owner; do not infer ownership from public access")
    if "vuhoainam-telegram-zalo-login" in config.get("plugins", {}).get("entries", {}):
        raise ValueError("Legacy QR command exists; migrate it explicitly to avoid duplicate registration")
    if agent not in config.get("agents", {}).get("entries", {}):
        raise ValueError("Selected agent does not exist")
    for channel, account in (("telegram", telegram_account), ("zalouser", zalo_account)):
        provider = config.get("channels", {}).get(channel, {})
        accounts = provider.get("accounts") or {"default": provider}
        if not provider or account not in accounts or accounts[account].get("enabled") is False:
            raise ValueError("Selected channel account is missing or disabled")
        routes = {binding.get("agentId") for binding in config.get("bindings", [])
                  if binding.get("match", {}).get("channel") == channel
                  and binding.get("match", {}).get("accountId") == account}
        if routes != {agent}:
            raise ValueError("Selected accounts must bind only to the selected agent")
    return {"pluginId": PLUGIN_ID, "runtimeRoot": str(root), "runtimeHome": str(home),
            "agentId": agent, "telegramAccount": telegram_account, "zaloAccount": zalo_account,
            "cliCommand": str(node), "cliPrefix": [str(cli_entry)]}


def _is_link_or_junction(path):
    if path.is_symlink():
        return True
    if not path.exists():
        return False
    try:
        st = os.lstat(path)
        attrs = getattr(st, "st_file_attributes", 0)
        if not (attrs & 0x400):
            return False
        tag = getattr(st, "st_reparse_tag", 0)
        if tag:
            if (tag & 0xF000FFFF) == 0x9000001A:
                return False
            return tag in (
                getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C),
                getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003),
            )
        return True
    except OSError:
        return True


def has_reparse_point(path, stop_at=None):
    current = Path(path)
    stop_resolved = None
    if stop_at is not None and Path(stop_at).exists():
        try:
            stop_resolved = Path(stop_at).resolve()
        except OSError:
            stop_resolved = None
    while True:
        if stop_resolved is not None and current.exists():
            try:
                if current.resolve() == stop_resolved:
                    break
            except OSError:
                pass
        if _is_link_or_junction(current):
            return True
        parent = current.parent
        if parent == current:
            break
        current = parent
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "home", "node", "cli-entry"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--telegram-account", required=True)
    parser.add_argument("--zalo-account", default="default")
    parser.add_argument("--agent", default="main")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--ensure", action="store_true")
    args = parser.parse_args()
    raw_items = (args.root, args.home, args.node, args.cli_entry)
    for item in raw_items:
        if not item.is_absolute() or item.is_symlink() or not item.exists():
            raise ValueError("Require existing absolute, non-symlink paths")
    if (has_reparse_point(args.root, stop_at=args.home)
            or _is_link_or_junction(args.node)
            or has_reparse_point(args.cli_entry, stop_at=args.root)):
        raise ValueError("Require existing absolute, non-symlink paths")
    root, home, node, cli_entry = (item.resolve() for item in raw_items)
    config_path = root / "openclaw.json"
    if config_path.is_symlink():
        raise ValueError("Refusing symlinked configuration")
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    settings = selected_settings(config, root, home, node, cli_entry,
                                 args.telegram_account, args.zalo_account, args.agent)
    plugin = root / "tools" / PLUGIN_ID
    if has_reparse_point(plugin, stop_at=root) or plugin.resolve() != plugin:
        raise ValueError("Refusing symlinked plugin path")
    if any((plugin / name).is_symlink() for name in ("settings.json", "index.mjs", "package.json", "openclaw.plugin.json")):
        raise ValueError("Refusing symlinked plugin files")
    environment = {**os.environ, "HOME": str(home), "OPENCLAW_STATE_DIR": str(root),
                   "OPENCLAW_CONFIG_PATH": str(config_path)}
    for variable in ("OPENCLAW_HOME", "OPENCLAW_PROFILE"):
        environment.pop(variable, None)

    def run(arguments):
        result = subprocess.run([str(node), str(cli_entry), *arguments], env=environment,
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        if result.returncode:
            raise RuntimeError("Native QR plugin CLI step failed; existing secrets must not be printed")
        return result.stdout

    def run_doctor():
        result = subprocess.run([str(node), str(cli_entry), "plugins", "doctor", "--json"], env=environment,
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        if result.returncode == 0:
            return
        try:
            doc = json.loads(result.stdout[result.stdout.index("{"):]) if "{" in result.stdout else None
        except ValueError:
            doc = None
        diagnostics = doc.get("diagnostics", []) if isinstance(doc, dict) else []
        provenance_only = bool(doc and diagnostics) and all(
            d.get("level") == "warn"
            and d.get("pluginId") != PLUGIN_ID
            and str(d.get("message", "")).startswith("OpenClaw can't verify where this plugin came from.")
            for d in diagnostics
        ) and not any(doc.get(k) for k in ("pluginErrors", "sourceShadowing", "configurationWarnings"))
        if not provenance_only:
            raise RuntimeError("Native QR plugin CLI step failed; existing secrets must not be printed")

    supported_core_version(run(["--version"]))
    expected_package = package_metadata(PLUGIN_ID)
    if args.ensure and (plugin / "settings.json").is_file() and (plugin / "index.mjs").is_file():
        matching = json.loads((plugin / "settings.json").read_text(encoding="utf-8-sig")) == settings
        matching = matching and (plugin / "index.mjs").read_bytes() == (SKILL_ROOT / "assets/index.mjs").read_bytes()
        matching = matching and (plugin / "package.json").is_file()
        matching = matching and json.loads((plugin / "package.json").read_text(encoding="utf-8-sig")) == expected_package
        if matching and config.get("plugins", {}).get("entries", {}).get(PLUGIN_ID, {}).get("enabled"):
            sync_workspace_guidance(root)
            validate_loaded_plugin(run, PLUGIN_ID)
            print("native_owner_qr=unchanged_final_probe_required")
            return
    run(["config", "validate", "--json"])
    if args.dry_run:
        print("native_owner_qr=ready_no_changes")
        return
    if args.check:
        if json.loads((plugin / "package.json").read_text(encoding="utf-8-sig")) != expected_package:
            raise ValueError("Native QR package compatibility metadata is outdated")
        if json.loads((plugin / "settings.json").read_text(encoding="utf-8-sig")) != settings:
            raise ValueError("Native QR settings do not match the selected instance")
        if (plugin / "index.mjs").read_bytes() != (SKILL_ROOT / "assets/index.mjs").read_bytes():
            raise ValueError("Native QR asset differs from manifest")
        if not config.get("plugins", {}).get("entries", {}).get(PLUGIN_ID, {}).get("enabled"):
            raise ValueError("Native QR plugin is not enabled")
        run_doctor()
        validate_loaded_plugin(run, PLUGIN_ID)
        print("native_owner_qr=verified_pending_live_test")
        return
    backup = root / "backups" / ("owner-qr-" + datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    backup.mkdir(parents=True, mode=0o700)
    shutil.copy2(config_path, backup / "openclaw.json")
    (backup / "openclaw.json").chmod(0o600)
    existed = plugin.exists()
    if existed:
        shutil.copytree(plugin, backup / "plugin")
    try:
        write_json(plugin / "settings.json", settings)
        shutil.copy2(SKILL_ROOT / "assets/index.mjs", plugin / "index.mjs")
        write_json(plugin / "package.json", expected_package)
        write_json(plugin / "openclaw.plugin.json", {"id": PLUGIN_ID, "name": "Telegram Owner Zalo QR Login",
                   "categories": ["other"],
                   "commandAliases": [
                       {"name": "zaloqr", "kind": "runtime-slash"},
                       {"name": "zalostatus", "kind": "runtime-slash"},
                       {"name": "zalopair", "kind": "runtime-slash"},
                       {"name": "addowner", "kind": "runtime-slash"},
                   ],
                   "activation": {"onStartup": True},
                   "contracts": {"tools": ["telegram_zalo_login_qr", "emtroly_owner_grant"]},
                   "configSchema": {"type": "object", "additionalProperties": False, "properties": {}}})
        sync_workspace_guidance(root)
        try:
            run(["plugins", "install", "--link", str(plugin), "--force", "--accept-capabilities"])
            run(["plugins", "enable", PLUGIN_ID, "--accept-capabilities"])
        except RuntimeError:
            if os.name != "nt":
                raise
            live_cfg = json.loads(config_path.read_text(encoding="utf-8-sig"))
            plugins_cfg = live_cfg.setdefault("plugins", {})
            load_paths = plugins_cfg.setdefault("load", {}).setdefault("paths", [])
            norm_plugin = str(plugin).replace("\\", "/")
            if not any(Path(p) == plugin for p in load_paths if isinstance(p, str)):
                load_paths.append(norm_plugin)
            plugins_cfg.setdefault("entries", {})[PLUGIN_ID] = {"enabled": True}
            write_json(config_path, live_cfg)
            try:
                run(["plugins", "enable", PLUGIN_ID, "--accept-capabilities"])
            except RuntimeError:
                pass
        run(["config", "validate", "--json"])
        run_doctor()
        validate_loaded_plugin(run, PLUGIN_ID)
    except Exception:
        shutil.copy2(backup / "openclaw.json", config_path)
        shutil.rmtree(plugin)
        if existed:
            shutil.copytree(backup / "plugin", plugin)
        raise
    print("native_owner_qr=installed_plugin_reload_required")


if __name__ == "__main__":
    main()
