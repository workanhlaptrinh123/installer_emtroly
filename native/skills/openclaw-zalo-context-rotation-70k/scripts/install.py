#!/usr/bin/env python3
"""Install one member's Zalo context rotation; default is read-only dry-run."""

import argparse
import contextlib
from datetime import datetime, timezone
try:
    import fcntl
except ImportError:
    import msvcrt, os as _os_lock

    class _WinFcntl:
        LOCK_SH, LOCK_EX, LOCK_NB, LOCK_UN = 1, 2, 4, 8

        @staticmethod
        def flock(fd, operation):
            fileno = fd if isinstance(fd, int) else fd.fileno()
            _os_lock.lseek(fileno, 0, _os_lock.SEEK_SET)
            if operation & 8:
                try:
                    msvcrt.locking(fileno, msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
                return
            try:
                msvcrt.locking(fileno, msvcrt.LK_NBLCK if (operation & 4) else msvcrt.LK_LOCK, 1)
            except OSError as exc:
                raise BlockingIOError(str(exc)) from exc

    fcntl = _WinFcntl()
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import sqlite3
import subprocess
import sys
import tempfile


SCRIPTS = Path(__file__).resolve().parent


def execute(command, **kwargs):
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=90, **kwargs)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("required command unavailable or timed out") from exc


def crontab():
    result = execute(["crontab", "-l"])
    if result.returncode == 1 and "no crontab" in result.stderr.lower():
        return ""
    if result.returncode:
        raise RuntimeError("cannot read existing crontab")
    return result.stdout


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container", required=True)
    parser.add_argument("--member-label", required=True)
    parser.add_argument("--member-home", required=True)
    parser.add_argument("--member-data-dir", type=Path, required=True)
    parser.add_argument("--agent", default="main")
    parser.add_argument("--threshold", type=int, default=70000)
    parser.add_argument("--idle-seconds", type=int, default=180)
    parser.add_argument("--center-dir", type=Path, default=Path("/root/Automation/watchdog/shared_self_healing"))
    parser.add_argument("--backup-root", type=Path, default=Path("/root/_Backups"))
    parser.add_argument("--runtime-name", default="rotate_zalo_sessions_70k.py",
                        help="File name of the runner under <center>/scripts. Use a dedicated name to leave other members' shared runner untouched.")
    parser.add_argument("--reset-receipt-mode", choices=("auto", "new-session-id", "reset-boundary"),
                        help="Receipt proof passed to the runner. OpenClaw 2026.10.6+ keeps the sessionId on reset: use reset-boundary or auto.")
    parser.add_argument("--handoff-dir", type=Path,
                        help="Member workspace memory directory (host path) for pre-reset handoff notes.")
    parser.add_argument("--workspace-dir", type=Path,
                        help="Member workspace (host path containing AGENTS.md). When given, the handoff and anti-stall rules are appended idempotently after a backup.")
    parser.add_argument("--resume-paused", action="store_true",
                        help="Re-enable this member's cron block when its only line is a '# PAUSED ... | <expected cron line>' comment.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    for value in (args.container, args.member_label, args.agent):
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", value):
            parser.error("container, member label and agent must be safe identifiers")
    if args.threshold <= 0 or args.idle_seconds < 180:
        parser.error("threshold must be positive; idle must be >= 180 seconds")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.py", args.runtime_name):
        parser.error("runtime name must be a simple .py file name")
    for path in (args.member_data_dir, args.center_dir, args.backup_root, Path(args.member_home), *(p for p in (args.handoff_dir, args.workspace_dir) if p)):
        if not path.is_absolute() or "\n" in str(path) or "\r" in str(path):
            parser.error("paths must be absolute and single-line")
    if any(character in str(args.center_dir) for character in " \t%"):
        parser.error("center path must be cron-safe (no whitespace or percent)")
    return args


def runtime_options(args):
    options = []
    if args.reset_receipt_mode:
        options += ["--reset-receipt-mode", args.reset_receipt_mode]
    if args.handoff_dir:
        options += ["--handoff-dir", str(args.handoff_dir)]
    return options


RULE_BLOCKS = (
    ("zalo-context-handoff", "agents-md-handoff-rule.md"),
    ("zalo-anti-stall", "agents-md-anti-stall-rule.md"),
)


def plan_agents(args):
    """Return the new AGENTS.md text (or None when nothing to do). Idempotent via BEGIN/END markers."""
    if not args.workspace_dir:
        return None
    path = args.workspace_dir / "AGENTS.md"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    changed = False
    for name, source in RULE_BLOCKS:
        begin, end = f"<!-- BEGIN {name} -->", f"<!-- END {name} -->"
        if text.count(begin) != text.count(end) or text.count(begin) > 1:
            raise RuntimeError("ambiguous AGENTS.md rule marker")
        if begin in text:
            continue
        body = (SCRIPTS.parent / "references" / source).read_text(encoding="utf-8").strip()
        text = text.rstrip("\n") + f"\n\n{begin}\n{body}\n{end}\n"
        changed = True
    return text if changed else None


def verify_target(args):
    config = args.member_data_dir / ".openclaw/openclaw.json"
    database = args.member_data_dir / ".openclaw/state/openclaw.sqlite"
    if not config.is_file() or not database.is_file():
        raise RuntimeError("member-data-dir must directly contain .openclaw config and state/openclaw.sqlite")
    result = execute(["docker", "inspect", "--format", '{"running":{{.State.Running}},"mounts":{{json .Mounts}}}', args.container])
    if result.returncode:
        raise RuntimeError("container inspection failed")
    metadata = json.loads(result.stdout)
    if not metadata.get("running"):
        raise RuntimeError("container is not running")
    internal = PurePosixPath(args.member_home) / ".openclaw/openclaw.json"
    mounts = [mount for mount in metadata["mounts"] if internal.is_relative_to(PurePosixPath(mount["Destination"]))]
    if not mounts:
        raise RuntimeError("active member HOME has no verifiable host mount")
    mount = max(mounts, key=lambda item: len(item["Destination"]))
    expected = Path(mount["Source"]) / str(internal.relative_to(PurePosixPath(mount["Destination"])))
    if expected.resolve() != config.resolve():
        raise RuntimeError("host member data does not match container HOME mount")
    command = [sys.executable, str(SCRIPTS / "rotate_zalo_sessions.py"),
               "--container", args.container, "--member-home", args.member_home,
               "--agent", args.agent, "--threshold", str(args.threshold),
               "--active-window-seconds", str(args.idle_seconds), "--dry-run"]
    command += runtime_options(args)
    result = execute(command)
    if result.returncode:
        raise RuntimeError("Gateway read-only rotation preflight failed")
    print(result.stdout.strip())


def read_registry(path):
    data = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(data, dict):
        raise RuntimeError("invalid watchdog registry")
    return data


def option(command, name):
    tokens = shlex.split(command)
    if name not in tokens:
        return None
    index = tokens.index(name) + 1
    if index >= len(tokens):
        raise RuntimeError("invalid existing registry command")
    return tokens[index]


def make_plan(args, registry, cron):
    key = f"member_{args.member_label}_sessions"
    prefix = f"agent:{args.agent}:zalouser:"
    for existing_key, entry in registry.items():
        if not isinstance(entry, dict):
            raise RuntimeError("invalid existing registry entry")
        command = entry.get("run_command", "")
        if existing_key == key:
            if option(command, "--container") != args.container or option(command, "--key-prefix") != prefix:
                raise RuntimeError("project key already belongs to another scope")
        elif option(command, "--container") == args.container and option(command, "--key-prefix") == prefix:
            raise RuntimeError("another rotation job already covers this member; review before installing")
    runtime = args.center_dir / "scripts" / args.runtime_name
    if runtime.exists() and runtime.read_bytes() != (SCRIPTS / "rotate_zalo_sessions.py").read_bytes():
        raise RuntimeError("installed shared runtime differs; review upgrade rather than overwriting other members")
    command = shlex.join([sys.executable, str(runtime), "--container", args.container,
                         "--member-home", args.member_home, "--agent", args.agent,
                         "--key-prefix", prefix, "--threshold", str(args.threshold),
                         "--active-window-seconds", str(args.idle_seconds),
                         "--state-dir", str(args.center_dir / "state"), "--max-resets-per-run", "1",
                         *runtime_options(args)])
    updated = dict(registry)
    updated[key] = {
        "project_root": str(args.center_dir), "run_command": command,
        "log_file": str(args.center_dir / f"logs/{key}.log"),
        "lock_file": str(args.center_dir / f"state/{key}.lock"),
        "type": "openclaw_session", "ai_on_failure": False,
    }
    marker = f"member_{args.member_label}_sessions_70k"
    begin, end = f"# BEGIN {marker}", f"# END {marker}"
    lines = cron.splitlines()
    if lines.count(begin) != lines.count(end) or lines.count(begin) > 1:
        raise RuntimeError("ambiguous cron marker")
    if begin in lines:
        start, finish = lines.index(begin), lines.index(end)
        if finish <= start:
            raise RuntimeError("invalid cron marker order")
        outside = lines[:start] + lines[finish + 1:]
        expected = f"* * * * * {shlex.quote(str(args.center_dir / 'run_project.sh'))} {key}"
        middle = lines[start + 1:finish]
        paused = (args.resume_paused and len(middle) == 1
                  and re.fullmatch(r"#\s*PAUSED[^|]*\|\s*" + re.escape(expected), middle[0].strip()) is not None)
        if middle != [expected] and not paused:
            raise RuntimeError("existing cron block differs; review it before replacement (use --resume-paused for a PAUSED block)")
        if paused:
            lines[start + 1:finish] = [expected]
            outside = lines[:start] + lines[finish + 1:]
    else:
        outside = lines
    if any(not line.lstrip().startswith("#") and re.search(r"(?<!\S)" + re.escape(key) + r"(?!\S)", line) for line in outside):
        raise RuntimeError("rotation is scheduled outside its marker; resolve duplicate first")
    block = [begin, f"* * * * * {shlex.quote(str(args.center_dir / 'run_project.sh'))} {key}", end]
    if begin not in lines:
        lines.extend(block)
    return key, updated, "\n".join(lines) + "\n"


def atomic_write(path, content, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=".rotation-")
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(name, mode)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def apply_plan(args, path, key, registry, cron, previous_cron, previous_registry=None):
    if previous_registry is not None and read_registry(path) != previous_registry:
        raise RuntimeError("registry changed before apply; inspect before retry")
    registry_before = path.read_bytes() if path.exists() else None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    backup = args.backup_root / f"{key}-70k" / stamp
    backup.mkdir(parents=True, mode=0o700)
    print(f"backup={backup}", flush=True)
    atomic_write(backup / "crontab.before", previous_cron.encode())
    if path.exists():
        atomic_write(backup / "project_config.json.before", path.read_bytes())
    else:
        atomic_write(backup / "registry-was-absent", b"\n")
    atomic_write(backup / "openclaw.json", (args.member_data_dir / ".openclaw/openclaw.json").read_bytes())
    source = args.member_data_dir / ".openclaw/state/openclaw.sqlite"
    with contextlib.closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as database:
        with contextlib.closing(sqlite3.connect(backup / "openclaw.sqlite")) as destination:
            database.backup(destination)
    (backup / "openclaw.sqlite").chmod(0o600)
    agents_text = plan_agents(args)
    if args.workspace_dir and (args.workspace_dir / "AGENTS.md").exists():
        atomic_write(backup / "AGENTS.md.before", (args.workspace_dir / "AGENTS.md").read_bytes())
    launcher = args.center_dir / "run_project.sh"
    if not launcher.exists():
        atomic_write(launcher, (SCRIPTS / "run_project.sh").read_bytes(), 0o750)
    elif not launcher.is_file() or not os.access(launcher, os.X_OK):
        raise RuntimeError("existing shared launcher is not executable")
    atomic_write(args.center_dir / "scripts" / args.runtime_name, (SCRIPTS / "rotate_zalo_sessions.py").read_bytes(), 0o750)
    if args.handoff_dir:
        args.handoff_dir.mkdir(parents=True, exist_ok=True)
    if agents_text is not None:
        agents_path = args.workspace_dir / "AGENTS.md"
        mode = (agents_path.stat().st_mode & 0o777) if agents_path.exists() else 0o600
        atomic_write(agents_path, agents_text.encode("utf-8"), mode)
        print("agents_rules=added", flush=True)
    if (path.read_bytes() if path.exists() else None) != registry_before:
        raise RuntimeError("registry changed concurrently; inspect before retry")
    if crontab() != previous_cron:
        raise RuntimeError("crontab changed concurrently; inspect backup and registry before retry")
    atomic_write(path, (json.dumps(registry, ensure_ascii=False, indent=2) + "\n").encode())
    if cron != previous_cron and execute(["crontab", "-"], input=cron).returncode:
        raise RuntimeError("cron installation failed; inspect backup and registry before retry")
    if crontab() != cron:
        raise RuntimeError("cron readback differs; inspect before retry")
    print(f"installed={key} schedule=every_minute threshold={args.threshold} reset_limit=1")


def main():
    args = arguments()
    verify_target(args)
    path = args.center_dir / "project_config.json"
    if not args.apply:
        key, unused_registry, unused_cron = make_plan(args, read_registry(path), crontab())
        agents_text = plan_agents(args)
        print(f"mode=dry-run project={key} threshold={args.threshold} runtime={args.runtime_name} "
              f"receipt_mode={args.reset_receipt_mode or 'runner-default'} handoff_dir={'set' if args.handoff_dir else 'off'} "
              f"agents_rules={'would_add' if agents_text is not None else ('up_to_date' if args.workspace_dir else 'off')} writes=none")
        return 0
    if os.geteuid() != 0:
        raise RuntimeError("apply requires root for host cron, private backups and Docker")
    os.umask(0o077)
    args.center_dir.mkdir(parents=True, exist_ok=True)
    with (args.center_dir / ".zalo-rotation-install.lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        registry = read_registry(path)
        cron = crontab()
        key, updated, scheduled = make_plan(args, registry, cron)
        apply_plan(args, path, key, updated, scheduled, cron, registry)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as exc:
        print(f"installation_failed: {exc}; review any printed backup path before retry", file=sys.stderr)
        raise SystemExit(1)
    except (ValueError, OSError, sqlite3.Error):
        print("installation_failed: malformed metadata, file access or backup failure; inspect any printed backup before retry", file=sys.stderr)
        raise SystemExit(1)
