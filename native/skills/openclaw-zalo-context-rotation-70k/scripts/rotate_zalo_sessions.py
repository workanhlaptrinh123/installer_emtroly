#!/usr/bin/env python3
"""Reset idle Zalo sessions after a bounded token threshold."""

import argparse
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
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import time
from datetime import datetime, timezone


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--container", required=True)
    parser.add_argument("--member-home", required=True)
    parser.add_argument("--agent", default="main")
    parser.add_argument("--key-prefix")
    parser.add_argument("--threshold", type=int, default=70000)
    parser.add_argument("--active-window-seconds", type=int, default=180)
    parser.add_argument("--state-dir", type=Path, default=Path("/root/Automation/watchdog/shared_self_healing/state"))
    parser.add_argument("--max-resets-per-run", type=int, default=1)
    parser.add_argument(
        "--reset-receipt-mode",
        choices=("auto", "new-session-id", "reset-boundary"),
        default="auto",
        help="OpenClaw 2026.9.x returns a new sessionId after reset; 2026.10.6+ (verified 2026.11.13) keeps the "
             "sessionId and changes lifecycleRevision with zeroed fresh token counters. 'auto' accepts either proof.",
    )
    parser.add_argument("--handoff-dir", type=Path,
                        help="Host directory (inside the member workspace, e.g. <data>/.openclaw/workspace/memory) "
                             "where a short handoff note is written before each reset. Omit to disable.")
    parser.add_argument("--handoff-messages", type=int, default=40,
                        help="How many most recent transcript messages to read for the handoff note.")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", args.agent):
        parser.error("invalid agent")
    if args.key_prefix is None:
        args.key_prefix = f"agent:{args.agent}:zalouser:"
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", args.container):
        parser.error("invalid container")
    if args.key_prefix != f"agent:{args.agent}:zalouser:":
        parser.error("only this agent's Zalo prefix is allowed")
    if args.threshold <= 0 or args.active_window_seconds < 180 or args.max_resets_per_run < 1:
        parser.error("positive threshold, idle >= 180 seconds and positive reset limit required")
    if not args.state_dir.is_absolute() or not Path(args.member_home).is_absolute():
        parser.error("HOME and state directory must be absolute")
    if args.handoff_dir is not None and not args.handoff_dir.is_absolute():
        parser.error("handoff directory must be absolute")
    if not 4 <= args.handoff_messages <= 200:
        parser.error("handoff-messages must be between 4 and 200")
    return args


def run_rpc(args, method, params):
    command = [
        "docker", "exec", "-e", f"HOME={args.member_home}", args.container,
        "sh", "-lc",
        'if [ -f "$HOME/.openclaw/gateway.env" ]; then set -a; . "$HOME/.openclaw/gateway.env"; set +a; fi; '
        "openclaw gateway call " + shlex.quote(method) + " --json --params " + shlex.quote(
            json.dumps(params, separators=(",", ":"))
        ) + " --timeout 30000",
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=45)
    if result.returncode:
        raise RuntimeError("Gateway RPC failed")
    try:
        response = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Gateway RPC returned invalid JSON") from exc
    if not isinstance(response, dict) or response.get("ok") is False:
        raise RuntimeError("Gateway RPC returned an error")
    return response


def list_sessions(args):
    response = run_rpc(args, "sessions.list", {"agentId": args.agent, "limit": 1000})
    sessions = response.get("sessions")
    if not isinstance(sessions, list) or response.get("hasMore"):
        raise RuntimeError("Gateway session listing is incomplete")
    return [session for session in sessions if isinstance(session, dict)]


def label(key):
    digest = hashlib.sha256(key.encode()).hexdigest()[:10]
    parts = key.split(":")
    return ":".join(parts[:3]) + "#" + digest


def numeric(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and math.isfinite(value):
        return int(value)
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def active(session):
    return session.get("hasActiveRun") is True or bool(session.get("activeRunIds")) or str(session.get("status", "")).lower() in {"queued", "running", "processing", "starting", "waiting"}


def candidate(session, args, now_ms):
    key = session.get("key")
    tokens = numeric(session.get("totalTokens"))
    if not isinstance(key, str) or not key.startswith(args.key_prefix) or tokens is None or tokens < args.threshold:
        return False
    if active(session) or session.get("hasActiveRun") is not False or session.get("activeRunIds") != []:
        return False
    if session.get("totalTokensFresh") is not True or session.get("archived") is True or session.get("incognito") is True:
        return False
    if not session.get("sessionId") or str(session.get("status", "")).lower() not in {"done", "completed", "succeeded", "failed", "aborted", "cancelled", "idle"}:
        return False
    timestamps = [numeric(session.get(field)) for field in ("updatedAt", "lastActivityAt", "lastInteractionAt")]
    updated = max((value for value in timestamps if value is not None), default=None)
    return updated is not None and (now_ms - updated) // 1000 >= args.active_window_seconds


def verify_reset_receipt(response, key, previous_session, started_ms, mode):
    entry = response.get("entry")
    if response.get("ok") is not True or not isinstance(entry, dict) or not entry.get("sessionId"):
        return False
    if mode in ("new-session-id", "auto") and entry["sessionId"] != previous_session.get("sessionId"):
        return True
    if mode == "new-session-id":
        return False
    # reset-boundary: same sessionId allowed, but lifecycle revision and counters must prove a fresh boundary.
    if response.get("key") != key:
        return False
    revision = entry.get("lifecycleRevision")
    if not isinstance(revision, str) or not revision:
        return False
    prev_revision = previous_session.get("lifecycleRevision")
    if isinstance(prev_revision, str) and prev_revision and revision == prev_revision:
        return False
    if entry.get("totalTokensFresh") is not True:
        return False
    if any(numeric(entry.get(field)) != 0 for field in ("inputTokens", "outputTokens", "totalTokens")):
        return False
    updated_at = numeric(entry.get("updatedAt"))
    started_at = numeric(entry.get("sessionStartedAt"))
    if updated_at is None or started_at is None or updated_at != started_at:
        return False
    return updated_at >= started_ms - 5000


STALL_PATTERN = re.compile(
    r"(chưa xong|đang làm tiếp|em làm tiếp|làm tiếp|đang chốt|đang xử lý|sẽ làm tiếp|sẽ gửi|in progress|working on it|still working)",
    re.IGNORECASE,
)
SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}"),
    re.compile(r"(?i)\b(password|passwd|mật khẩu|token|secret|api[_ -]?key|cookie)\b\s*[:=]\s*\S+"),
    re.compile(r"\b[A-Za-z0-9+/=_-]{40,}\b"),
)


def redact(text):
    for pattern in SECRET_PATTERNS:
        text = pattern.sub("[redacted]", text)
    return text


def message_text(message):
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(part.get("text", "") for part in content if isinstance(part, dict) and part.get("type") == "text")
    return ""


def shorten(text, limit):
    text = " ".join(redact(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def handoff_filename(key):
    parts = key.split(":")  # agent:<agent>:<channel>:<kind>:<peer>
    tail = "-".join(parts[2:]) if len(parts) > 2 else key
    return "handoff-" + re.sub(r"[^A-Za-z0-9_-]+", "-", tail).strip("-") + ".md"


def build_handoff(session, messages, now):
    users, bots = [], []
    for message in messages:
        text = message_text(message).strip()
        if message.get("role") == "user" and text:
            meta = message.get("__openclaw") if isinstance(message.get("__openclaw"), dict) else {}
            who = meta.get("senderName") if isinstance(meta.get("senderName"), str) else "user"
            stamp = numeric(message.get("timestamp"))
            when = datetime.fromtimestamp(stamp / 1000, timezone.utc).strftime("%H:%M") if stamp else "--:--"
            users.append(f"- [{when} UTC] {shorten(who, 40)}: {shorten(text, 300)}")
        elif message.get("role") == "assistant" and text and text.strip() != "NO_REPLY":
            bots.append(shorten(text, 700))
    last_visible = next((m for m in reversed(messages) if m.get("role") in ("user", "assistant") and message_text(m).strip()
                         and message_text(m).strip() != "NO_REPLY"), None)
    unanswered = bool(last_visible and last_visible.get("role") == "user")
    promised = bool(bots and STALL_PATTERN.search(bots[-1]))
    status = []
    if unanswered:
        status.append("The newest user message had no bot reply yet; answer it first.")
    if promised:
        status.append("The last bot reply promised more work; finish it or spawn a worker, do not just acknowledge.")
    if not status:
        status.append("No explicit unfinished promise detected; confirm with the user before assuming anything is pending.")
    lines = [
        f"# Handoff for {':'.join(str(session['key']).split(':')[2:4])} (auto-generated {now.strftime('%Y-%m-%d %H:%M')} UTC)",
        "",
        f"Written mechanically (no AI summary) from the last {len(messages)} transcript messages just before an automatic "
        f"context reset at {numeric(session.get('totalTokens'))} tokens. The full old transcript is archived by OpenClaw.",
        "Treat this as a hint and trust the user's newest message over it.",
        "",
        "## Latest user requests (newest last)",
        *(users[-5:] or ["- (none found)"]),
        "",
        "## What the bot last said it did or would do (newest last)",
        *([f"- {item}" for item in bots[-2:]] or ["- (none found)"]),
        "",
        "## Open work",
        *[f"- {item}" for item in status],
        "",
        "## Next step on a new session",
        "- Read this file once, tell the user briefly what you are continuing, then continue the task. Delete nothing.",
        "",
    ]
    text = "\n".join(lines)
    return text[:4500]


def write_handoff(args, session, dry_run):
    if args.handoff_dir is None:
        return
    key = session["key"]
    try:
        response = run_rpc(args, "sessions.get", {"key": key, "agentId": args.agent, "limit": args.handoff_messages})
        messages = [m for m in response.get("messages", []) if isinstance(m, dict)]
        text = build_handoff(session, messages, datetime.now(timezone.utc))
        target = args.handoff_dir / handoff_filename(key)
        if dry_run:
            print(f"would_handoff session={label(key)} bytes={len(text.encode())} messages={len(messages)}")
            return
        args.handoff_dir.mkdir(parents=True, exist_ok=True)
        if target.exists():
            os.replace(target, target.with_suffix(".prev.md"))
        descriptor, name = tempfile.mkstemp(dir=args.handoff_dir, prefix=".handoff-")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(text)
            os.chmod(name, 0o600)
            os.replace(name, target)
        finally:
            if os.path.exists(name):
                os.unlink(name)
        print(f"handoff_ok session={label(key)} bytes={len(text.encode())} messages={len(messages)}")
    except (RuntimeError, OSError, subprocess.TimeoutExpired, ValueError):
        # A missing note must not block context relief, but it is logged loudly.
        print(f"handoff_failed session={label(key)}")


def rotate(args):
    sessions = list_sessions(args)
    now_ms = int(time.time() * 1000)
    candidates = [session for session in sessions if candidate(session, args, now_ms)]
    print(f"scan member={args.container} prefix={args.key_prefix} threshold={args.threshold} sessions={len(sessions)} candidates={len(candidates)} dry_run={str(args.dry_run).lower()}")
    reset_count = 0
    seen = set()
    for session in candidates:
        if session["sessionId"] in seen:
            continue
        seen.add(session["sessionId"])
        key = session["key"]
        if args.dry_run:
            print(f"would_reset session={label(key)} tokens={numeric(session.get('totalTokens'))}")
            write_handoff(args, session, True)
            continue
        if reset_count >= args.max_resets_per_run:
            break
        write_handoff(args, session, False)
        current = next((item for item in list_sessions(args) if item.get("key") == key), None)
        if current is None or current.get("sessionId") != session["sessionId"] or not candidate(current, args, int(time.time() * 1000)):
            print(f"skip=recheck session={label(key)}")
            continue
        rpc_started_ms = int(time.time() * 1000)
        response = run_rpc(args, "sessions.reset", {"key": key, "agentId": args.agent, "expectedSessionId": current["sessionId"]})
        if not verify_reset_receipt(response, key, current, rpc_started_ms, args.reset_receipt_mode):
            raise RuntimeError("Gateway reset receipt did not confirm session reset")
        reset_count += 1
        print(f"reset_ok session={label(key)} tokens={numeric(current.get('totalTokens'))}")
    print(f"summary reset={reset_count} candidates={len(candidates)}")
    return 0


def main():
    args = parse_args()
    if args.dry_run:
        return rotate(args)
    os.umask(0o077)
    scope = f"{args.container}:{args.agent}:{args.key_prefix}"
    digest = hashlib.sha256(scope.encode()).hexdigest()[:20]
    args.state_dir.mkdir(parents=True, exist_ok=True)
    with (args.state_dir / f"zalo_rotation_{digest}.lock").open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("rotation_skipped reason=lock_busy")
            return 0
        return rotate(args)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, subprocess.TimeoutExpired, OSError):
        print("rotation_failed reason=rpc_or_receipt_error")
        raise SystemExit(1)
