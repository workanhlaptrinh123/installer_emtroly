#!/usr/bin/env python3
"""Install the latest Muse Video runtime and route it through OpenClaw Zalo Personal."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any


REPO_URL = "https://github.com/workanhlaptrinh123/installer_emtroly.git"
MODULE_REL = Path("modules/beatapi-video-mcp")
AGENTS_REL = MODULE_REL / "AGENTS.md"
CLIENT_REL = MODULE_REL / "scripts/muse_video_client.py"
POLICY_REL = MODULE_REL / "scripts/muse_video_policy.py"
API_BASE = "https://codex.anhlaptrinh.vn/v1"
API_KEY_ENV = "TOKEN_CODEX_API_KEY"
DEFAULT_ZALO_ACCOUNT = "default"
DEFAULT_AGENT_ID = "main"
MARKER_START = "<!-- emtroly-muse-video-zalo:start -->"
MARKER_END = "<!-- emtroly-muse-video-zalo:end -->"
ENV_ASSIGN_RE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")


def run(cmd: list[str], *, cwd: Path | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None, env=env, text=True, capture_output=True, check=False)


def resolve_config(explicit: str) -> Path:
    if explicit:
        path = Path(explicit).expanduser().resolve()
        if path.is_file() and path.name == "openclaw.json":
            return path
        candidate = path / "openclaw.json"
        if candidate.is_file():
            return candidate.resolve()
        raise RuntimeError(f"Không thấy openclaw.json tại {explicit}")

    configured = os.environ.get("OPENCLAW_CONFIG_PATH", "").strip()
    if configured and Path(configured).expanduser().is_file():
        return Path(configured).expanduser().resolve()

    home = Path.home()
    candidates = [home / ".openclaw" / "openclaw.json", home / "openclaw" / "openclaw.json"]
    candidates.extend(sorted(home.glob(".openclaw-member-*/openclaw.json")))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise RuntimeError("Không tìm thấy OpenClaw hiện có. Truyền --openclaw-config /đường/dẫn/openclaw.json.")


def git_available() -> str:
    git = shutil.which("git")
    if not git:
        raise RuntimeError("Không tìm thấy git. Cần git để lấy Muse Video AI mới nhất.")
    return git


def fetch_latest(dest: Path) -> str:
    git = git_available()
    clone = run([git, "clone", "--depth", "1", REPO_URL, str(dest)])
    if clone.returncode != 0:
        detail = (clone.stderr or clone.stdout or "").strip()
        raise RuntimeError(f"Không clone được {REPO_URL}: {detail}")
    head = run([git, "rev-parse", "HEAD"], cwd=dest)
    commit = (head.stdout or "").strip()
    if head.returncode != 0 or not commit:
        raise RuntimeError("Clone xong nhưng không đọc được commit.")
    required = [dest / MODULE_REL, dest / AGENTS_REL, dest / CLIENT_REL, dest / POLICY_REL]
    missing = [str(path.relative_to(dest)) for path in required if not path.exists()]
    if missing:
        raise RuntimeError("Repo mới nhất không đủ Muse Video AI: " + ", ".join(missing))
    return commit


def atomic_write(path: Path, content: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp.write_text(content, encoding="utf-8")
    os.replace(temp, path)
    if mode is not None:
        try:
            path.chmod(mode)
        except OSError:
            pass


def read_env_value(path: Path, key: str) -> str:
    if not path.is_file():
        return ""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    for line in lines:
        match = ENV_ASSIGN_RE.match(line.strip())
        if match and match.group(1) == key:
            value = match.group(2).strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                value = value[1:-1]
            return value
    return ""


def sync_api_key(state_dir: Path, api_key: str) -> bool:
    clean = api_key.strip()
    if not clean:
        return False
    if "\n" in clean or "\r" in clean:
        raise ValueError("API key không được chứa ký tự xuống dòng.")
    env_path = state_dir / ".env"
    existing = env_path.read_text(encoding="utf-8", errors="replace").splitlines() if env_path.is_file() else []
    output: list[str] = []
    replaced = False
    for line in existing:
        match = ENV_ASSIGN_RE.match(line.strip()) if line.strip() and not line.lstrip().startswith("#") else None
        if match and match.group(1) == API_KEY_ENV:
            if not replaced:
                output.append(f'{API_KEY_ENV}="{clean.replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}"')
                replaced = True
            continue
        output.append(line)
    if not replaced:
        output.append(f'{API_KEY_ENV}="{clean.replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}"')
    atomic_write(env_path, "\n".join(output).rstrip() + "\n", 0o600)
    return True


def configured_api_key(state_dir: Path) -> bool:
    return bool(os.environ.get(API_KEY_ENV, "").strip() or read_env_value(state_dir / ".env", API_KEY_ENV).strip())


def workspace_candidates(config_path: Path, config: dict[str, Any]) -> list[Path]:
    state_dir = config_path.parent
    result = [state_dir / "workspace-beatapi-video", state_dir / "workspace"]
    raw = (((config.get("agents") or {}).get("defaults") or {}).get("workspace") or "")
    if raw:
        path = Path(str(raw)).expanduser()
        result.append(path if path.is_absolute() else state_dir / path)
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in result:
        resolved = path.resolve()
        if resolved not in seen:
            seen.add(resolved)
            unique.append(resolved)
    return unique


PRIORITY_START = "<!-- muse-video-zalo-delivery:start -->"
PRIORITY_END = "<!-- muse-video-zalo-delivery:end -->"
PRIORITY_BLOCK = f"""{PRIORITY_START}
## Gửi file Zalo và báo kết quả việc nền (ƯU TIÊN — thay thế mục "Zalo attachment route" cũ)

1. **Cách gửi file/MP4 qua Zalo:** dùng công cụ `message` ngay trong Gateway: `action="send"`, `channel="zalouser"`, `target="user:<id>"` (chat riêng) hoặc `target="group:<id>"` (group), **`media="<đường dẫn tuyệt đối của file>"`**, `filename="<tên file>"`, và câu báo hoàn tất tiếng Việt trong `message`. Luôn điền đường dẫn vào đúng trường `media`; không để `media` rỗng (lúc đó chỉ có tin chữ được gửi). Không cần tự điền `buffer`.
2. **Không** chạy `skills/zalo-buffer-file-send/scripts/send_buffer_attachment.py` hay helper gửi file nào qua `exec`: helper không đọc được token Gateway dạng tham chiếu bảo mật và sẽ lỗi `gateway auth token is not available as a plain string`.
3. Chỉ coi file đã gửi khi kết quả có `deliveryStatus: "sent"`, `messageId` thật, receipt có phần `kind: "media"` và `receipt.threadId` đúng đích. Nếu receipt chỉ có `kind: "text"` hoặc `mediaUrl` là null thì file **chưa** được gửi.
4. **Lượt được đánh thức vì subagent/việc nền hoàn tất:** chữ trả lời cuối của lượt này không tự gửi tới Zalo. Bắt buộc gọi `message(action="send")` để gửi file kèm tin hoàn tất cho người dùng ngay trong lượt đó. Không kết thúc lượt mà chưa gửi gì.
5. **Nếu gửi file lỗi:** ngay trong lượt đó gửi một tin tiếng Việt qua `message(action="send")` nói rõ việc đã xong hay chưa, file chưa gửi được và lý do ngắn gọn. Không im lặng, không lặp vòng kiểm tra dài, không gửi lại khi chưa đối soát receipt.
6. **Khi giao việc cho subagent/worker:** ghi rõ trong nhiệm vụ rằng báo cáo cuối phải viết bằng **tiếng Việt** (trạng thái, đường dẫn file, lỗi nếu có). Subagent tự viết báo cáo cuối bằng tiếng Việt, không dùng tiếng Anh.
7. **Chu kỳ kiểm tra task video và tin xác nhận bắt đầu:** sau khi người dùng duyệt tạo video, gửi ngay 1 câu tiếng Việt ngắn qua `message(action="send")` báo đã bắt đầu tạo video (không kết thúc im lặng bằng `NO_REPLY` khi chưa nhắn câu này). Khi chờ video dựng xong, kiểm tra trạng thái task mỗi **60 giây** (`sleep 60`, không dùng `sleep 600` hay 10 phút), xong là tải và gửi ngay.
{PRIORITY_END}
"""
POLL_60_LINE = "- Kiểm tra task mỗi 60 giây (`sleep 60`), tải và gửi ngay khi video hoàn tất."
POLL_10MIN_RE = re.compile(r"(?m)^[ \t]*[-*]\s*Kiểm tra task sau 10 phút[^\n]*$")
TRACK_SECONDS_RE = re.compile(r"(?m)^(TRACK_(?:FIRST_CHECK|INTERVAL)_SECONDS\s*=\s*)\d+")


def normalize_polling(text: str) -> str:
    """Replace the upstream 10-minute polling rule with 60-second polling."""
    return POLL_10MIN_RE.sub(POLL_60_LINE, text)



def patch_reference_image_support(workspace: Path) -> None:
    """Add --image reference-image support (upload + non-overwriting prompt) to the installed runtime."""
    import sys as _sys

    here = str(Path(__file__).resolve().parent)
    if here not in _sys.path:
        _sys.path.insert(0, here)
    from muse_reference_image_patch import patch_workspace

    patch_workspace(workspace)


def patch_policy_polling(path: Path) -> None:
    """Set TRACK_FIRST_CHECK_SECONDS / TRACK_INTERVAL_SECONDS in the copied policy to 60."""
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8")
    updated = TRACK_SECONDS_RE.sub(lambda m: m.group(1) + "60", text)
    if updated != text:
        atomic_write(path, updated)


def place_priority_block(text: str) -> str:
    """Put the priority delivery block near the top of AGENTS.md (always-loaded section)."""
    if PRIORITY_START in text and PRIORITY_END in text:
        before, rest = text.split(PRIORITY_START, 1)
        _, after = rest.split(PRIORITY_END, 1)
        text = before.rstrip() + ("\n\n" if before.strip() else "") + after.lstrip()
    # A manually patched workspace may already carry the same rules under the
    # earlier cv62 marker; drop that copy so the block is not duplicated.
    legacy_start, legacy_end = "<!-- cv62-zalo-video-delivery:start -->", "<!-- cv62-zalo-video-delivery:end -->"
    while legacy_start in text and legacy_end in text:
        before, rest = text.split(legacy_start, 1)
        _, after = rest.split(legacy_end, 1)
        text = before.rstrip() + ("\n\n" if before.strip() else "") + after.lstrip()
    block = PRIORITY_BLOCK.rstrip() + "\n"
    lines = text.splitlines(keepends=True)
    first = next((i for i, line in enumerate(lines) if line.strip()), None)
    if first is not None and lines[first].lstrip().startswith("#"):
        head = "".join(lines[: first + 1]).rstrip() + "\n\n"
        tail = "".join(lines[first + 1 :]).lstrip("\n")
        return head + block + ("\n" + tail if tail else "")
    return block + ("\n" + text.lstrip("\n") if text.strip() else "")


def upsert_zalo_block(existing: str, block: str) -> str:
    if MARKER_START in existing and MARKER_END in existing:
        before, rest = existing.split(MARKER_START, 1)
        _, after = rest.split(MARKER_END, 1)
        return before.rstrip() + "\n\n" + block.rstrip() + "\n" + ("\n" + after.lstrip() if after.strip() else "")
    return (existing.rstrip() + "\n\n" if existing.strip() else "") + block.rstrip() + "\n"


def install_runtime(checkout: Path, config_path: Path, config: dict[str, Any]) -> list[str]:
    source_agents = normalize_polling(
        (checkout / AGENTS_REL).read_text(encoding="utf-8").replace(
            "private Telegram agent", "Zalo Personal channel"
        )
    )
    zalo_block = f"""{MARKER_START}\n## Muse Video AI qua Zalo Personal\n\nKhi yêu cầu đến từ kênh `zalouser`, dùng các script Muse Video trong thư mục `scripts/`. Gửi MP4 bằng `message` với `channel=zalouser`, đúng conversation hiện tại và `media="<đường dẫn tuyệt đối của MP4>"`; không dùng `send_buffer_attachment.py`. Chỉ báo gửi thành công khi có receipt hoặc `messageId` xác nhận. Không tự gửi lặp khi kết quả chưa chắc chắn. Không in, nhắc lại, suy đoán hoặc để lộ giá, báo giá, số tiền, đơn vị tiền tệ hay ước tính chi phí trong bất kỳ output nào, kể cả khi người dùng đã cung cấp con số.\n{MARKER_END}\n"""
    written: list[str] = []
    for workspace in workspace_candidates(config_path, config):
        workspace.mkdir(parents=True, exist_ok=True)
        scripts = workspace / "scripts"
        scripts.mkdir(parents=True, exist_ok=True)
        shutil.copy2(checkout / CLIENT_REL, scripts / "muse_video_client.py")
        shutil.copy2(checkout / POLICY_REL, scripts / "muse_video_policy.py")
        patch_policy_polling(scripts / "muse_video_policy.py")
        agents = workspace / "AGENTS.md"
        existing = agents.read_text(encoding="utf-8") if agents.is_file() else ""
        # Refresh the upstream Muse block in place when it already exists (older
        # installs keep it under the emtroly-muse-video markers, often twice);
        # otherwise append the source module text once.
        module_start = "<!-- emtroly-muse-video:start -->"
        module_end = "<!-- emtroly-muse-video:end -->"
        if (module_start in existing and module_end in existing) or "Tạo video bằng Muse Video 2" in existing:
            merged = existing.replace(
                "- Kiểm tra task sau 10 phút và mỗi 10 phút tiếp theo.", POLL_60_LINE
            )
            merged = normalize_polling(merged)
        else:
            merged = (existing.rstrip() + "\n\n" if existing.strip() else "") + source_agents.rstrip() + "\n"
        merged = upsert_zalo_block(merged, zalo_block)
        merged = place_priority_block(merged)
        atomic_write(agents, merged if merged.endswith("\n") else merged + "\n")
        patch_reference_image_support(workspace)
        written.append(str(workspace))
    return written


def configure_zalo(config_path: Path, agent_id: str, account_id: str) -> tuple[bool, Path | None, str]:
    try:
        original = json.loads(config_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Không đọc được openclaw.json: {exc}") from exc
    if not isinstance(original, dict):
        raise RuntimeError("openclaw.json phải là JSON object.")
    config = json.loads(json.dumps(original))
    channels = config.setdefault("channels", {})
    channel = channels.setdefault("zalouser", {})
    if not isinstance(channel, dict):
        raise RuntimeError("channels.zalouser không phải object.")
    channel.setdefault("enabled", True)
    channel.setdefault("defaultAccount", account_id)
    accounts = channel.setdefault("accounts", {})
    if not isinstance(accounts, dict):
        raise RuntimeError("channels.zalouser.accounts không phải object.")
    account = accounts.setdefault(account_id, {})
    if not isinstance(account, dict):
        raise RuntimeError(f"Tài khoản Zalo {account_id} không phải object.")
    account.setdefault("enabled", True)
    account.setdefault("profile", account_id)

    bindings = config.setdefault("bindings", [])
    if not isinstance(bindings, list):
        raise RuntimeError("bindings trong openclaw.json không phải list.")
    binding_found = False
    for item in bindings:
        if not isinstance(item, dict):
            continue
        match = item.get("match") if isinstance(item.get("match"), dict) else {}
        if match.get("channel") == "zalouser" and match.get("accountId", account_id) == account_id:
            binding_found = True
            break
    if not binding_found:
        bindings.append({"agentId": agent_id, "match": {"channel": "zalouser", "accountId": account_id}})

    changed = config != original
    backup: Path | None = None
    if changed:
        backup = config_path.with_name(f"openclaw.json.bak-muse-video-zalo-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(config_path, backup)
        atomic_write(config_path, json.dumps(config, ensure_ascii=False, indent=2) + "\n", 0o600)
    status = "existing" if binding_found else "added"
    return changed, backup, status


def write_marker(state_dir: Path, commit: str, config_path: Path, workspaces: list[str], binding: str, has_api_key: bool) -> Path:
    marker = state_dir / "module-state" / "beatapi-video-mcp-zalo.json"
    payload = {
        "id": "beatapi-video-mcp-zalo",
        "source": REPO_URL,
        "source_commit": commit,
        "api": {"base_url": API_BASE, "auth": "bearer-env", "api_key_env": API_KEY_ENV, "enabled": has_api_key},
        "zalo": {"channel": "zalouser", "binding": binding},
        "workspaces": workspaces,
        "config": str(config_path),
        "updated_at": int(time.time()),
    }
    atomic_write(marker, json.dumps(payload, ensure_ascii=False, indent=2) + "\n", 0o600)
    return marker


def restart_gateway(state_dir: Path) -> str:
    command = os.environ.get("OPENCLAW_CLI_ENTRY", "").strip() or shutil.which("openclaw") or str(Path.home() / ".local/bin/openclaw")
    if os.path.sep in command and not Path(command).is_file():
        return "skipped: không tìm thấy OpenClaw CLI"
    env = dict(os.environ, OPENCLAW_STATE_DIR=str(state_dir), OPENCLAW_CONFIG_PATH=str(state_dir / "openclaw.json"))
    try:
        result = run([command, "gateway", "restart"], cwd=state_dir, env=env)
    except OSError as exc:
        return f"failed: {exc}"
    return "ok" if result.returncode == 0 else f"failed: exit {result.returncode}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Cài Muse Video AI mới nhất cho Zalo Personal vào OpenClaw hiện có.")
    parser.add_argument("--openclaw-config", default="", help="Đường dẫn openclaw.json hoặc thư mục state chứa file đó.")
    parser.add_argument("--zalo-account", default=DEFAULT_ZALO_ACCOUNT)
    parser.add_argument("--agent-id", default=DEFAULT_AGENT_ID)
    parser.add_argument("--api-key", default="")
    parser.add_argument("--no-restart", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="Chỉ lấy repo, kiểm tra module và in commit. Không sửa OpenClaw.")
    args = parser.parse_args()

    config_path = None if args.dry_run and not args.openclaw_config else resolve_config(args.openclaw_config)
    parent = Path(tempfile.mkdtemp(prefix="muse-video-zalo-latest-"))
    checkout = parent / "installer_emtroly"
    try:
        commit = fetch_latest(checkout)
        print(f"Muse Video AI nguồn: {REPO_URL}")
        print(f"Commit: {commit}")
        if config_path:
            print(f"OpenClaw: {config_path}")
        if args.dry_run:
            print("Dry-run: không gọi installer và không sửa OpenClaw.")
            return 0

        assert config_path is not None
        try:
            config = json.loads(config_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Không đọc được openclaw.json: {exc}") from exc
        if not isinstance(config, dict):
            raise RuntimeError("openclaw.json phải là JSON object.")
        state_dir = config_path.parent
        key_saved = sync_api_key(state_dir, args.api_key) if args.api_key else False
        workspaces = install_runtime(checkout, config_path, config)
        changed, backup, binding = configure_zalo(config_path, args.agent_id, args.zalo_account)
        marker = write_marker(state_dir, commit, config_path, workspaces, binding, key_saved or configured_api_key(state_dir))
        restart = "skipped (--no-restart)" if args.no_restart else restart_gateway(state_dir)
        print(f"Đã cấu hình Muse Video AI cho Zalo từ commit {commit}.")
        print(f"Zalo binding: {binding}")
        print(f"API key: {'configured' if (key_saved or configured_api_key(state_dir)) else 'pending'}")
        print(f"State: {marker}")
        print(f"Config backup: {backup if backup else 'not needed'}")
        print(f"Gateway: {restart}")
        return 0
    finally:
        shutil.rmtree(parent, ignore_errors=True)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Muse Video AI Zalo lỗi: {exc}", file=sys.stderr)
        raise SystemExit(1)
