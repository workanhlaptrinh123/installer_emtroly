#!/usr/bin/env python3
from types import SimpleNamespace
from unittest.mock import patch
import importlib.util
from pathlib import Path
import tempfile
import time


path = Path(__file__).with_name("rotate_zalo_sessions.py")
spec = importlib.util.spec_from_file_location("rotation", path)
rotation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rotation)
args = SimpleNamespace(
    container="fixture", member_home="/root", agent="main",
    key_prefix="agent:main:zalouser:", threshold=70000,
    active_window_seconds=180, dry_run=False, state_dir=Path("/tmp"),
    max_resets_per_run=1, reset_receipt_mode="auto", handoff_dir=None, handoff_messages=40,
)
base = {
    "key": "agent:main:zalouser:direct:fixture", "totalTokens": 70000,
    "updatedAt": 700000, "sessionId": "old", "status": "done",
    "hasActiveRun": False, "activeRunIds": [], "totalTokensFresh": True,
    "archived": False,
}
assert rotation.candidate(base, args, 1000000)
for changes in (
    {"totalTokens": 69999}, {"hasActiveRun": True},
    {"activeRunIds": ["run"]}, {"status": "running"},
    {"updatedAt": 900000}, {"totalTokensFresh": False},
    {"archived": True}, {"sessionId": None},
):
    assert not rotation.candidate(dict(base, **changes), args, 1000000)
with patch.object(rotation, "list_sessions", side_effect=[[base], [base]]), \
     patch.object(rotation, "run_rpc", return_value={"ok": True, "entry": {"sessionId": "new"}}):
    assert rotation.rotate(args) == 0
args.dry_run = True
with patch.object(rotation, "list_sessions", return_value=[base]), \
     patch.object(rotation, "run_rpc") as rpc:
    assert rotation.rotate(args) == 0
    rpc.assert_not_called()
# --- 2026.10.6+/2026.11.13 receipt: same sessionId, new lifecycleRevision, zeroed fresh counters
now_ms = int(time.time() * 1000)
prev = dict(base, lifecycleRevision="rev-old")
boundary = {"ok": True, "key": base["key"], "entry": {
    "sessionId": "old", "lifecycleRevision": "rev-new", "totalTokensFresh": True,
    "inputTokens": 0, "outputTokens": 0, "totalTokens": 0, "updatedAt": now_ms, "sessionStartedAt": now_ms}}
assert rotation.verify_reset_receipt(boundary, base["key"], prev, now_ms, "reset-boundary")
assert rotation.verify_reset_receipt(boundary, base["key"], prev, now_ms, "auto")
assert not rotation.verify_reset_receipt(boundary, base["key"], prev, now_ms, "new-session-id")
same_rev = dict(boundary, entry=dict(boundary["entry"], lifecycleRevision="rev-old"))
assert not rotation.verify_reset_receipt(same_rev, base["key"], prev, now_ms, "auto")
assert not rotation.verify_reset_receipt(dict(boundary, entry=dict(boundary["entry"], totalTokens=5)), base["key"], prev, now_ms, "auto")
assert rotation.verify_reset_receipt({"ok": True, "entry": {"sessionId": "new"}}, base["key"], prev, now_ms, "new-session-id")

# --- handoff note
messages = [
    {"role": "user", "content": "làm tiếp biểu 35-72, password: hunter2", "timestamp": now_ms, "__openclaw": {"senderName": "Kiên"}},
    {"role": "assistant", "content": [{"type": "text", "text": "Chưa xong anh, em đang chốt lại."}]},
]
note = rotation.build_handoff(base, messages, rotation.datetime.now(rotation.timezone.utc))
assert "hunter2" not in note and "promised more work" in note and "Kiên" in note
assert rotation.handoff_filename("agent:main:zalouser:group:42") == "handoff-zalouser-group-42.md"
with tempfile.TemporaryDirectory() as directory:
    args.handoff_dir = Path(directory)
    args.dry_run = False
    calls = []
    def fake_rpc(a, method, params):
        calls.append(method)
        if method == "sessions.get":
            return {"messages": messages}
        return {"ok": True, "key": base["key"], "entry": {
            "sessionId": "old", "lifecycleRevision": "rev-new", "totalTokensFresh": True, "inputTokens": 0,
            "outputTokens": 0, "totalTokens": 0, "updatedAt": int(time.time() * 1000), "sessionStartedAt": int(time.time() * 1000)}}
    with patch.object(rotation, "list_sessions", side_effect=[[prev], [prev]]), patch.object(rotation, "run_rpc", side_effect=fake_rpc):
        assert rotation.rotate(args) == 0
    assert calls == ["sessions.get", "sessions.reset"], calls   # handoff is written before the reset
    written = list(Path(directory).glob("handoff-*.md"))
    assert len(written) == 1 and (written[0].stat().st_mode & 0o777) == 0o600
    # dry-run writes nothing and never calls reset
    written[0].unlink()
    args.dry_run = True
    calls.clear()
    with patch.object(rotation, "list_sessions", return_value=[prev]), patch.object(rotation, "run_rpc", side_effect=fake_rpc):
        assert rotation.rotate(args) == 0
    assert calls == ["sessions.get"] and not list(Path(directory).glob("handoff-*.md"))
    # a failing handoff must not block the reset
    args.dry_run = False
    def failing_rpc(a, method, params):
        if method == "sessions.get":
            raise RuntimeError("boom")
        return fake_rpc(a, method, params)
    with patch.object(rotation, "list_sessions", side_effect=[[prev], [prev]]), patch.object(rotation, "run_rpc", side_effect=failing_rpc):
        assert rotation.rotate(args) == 0
print("rotation_fixtures=11_passed handoff_and_receipt_fixtures_passed")
