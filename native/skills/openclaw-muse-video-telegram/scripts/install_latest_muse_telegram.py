#!/usr/bin/env python3
"""Fetch the latest Muse Video AI module and install its Telegram integration into an existing OpenClaw."""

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


REPO_URL = "https://github.com/workanhlaptrinh123/installer_emtroly.git"
MODULE_REL = Path("modules/beatapi-video-mcp")
HELPER_REL = Path("modules/video_telegram_access.py")
INSTALLER_REL = Path("modules/beatapi-video-mcp/installer/install_beatapi_mcp.py")
COST_GUARD_START = "<!-- emtroly-muse-video-cost-guard:start -->"
COST_GUARD_END = "<!-- emtroly-muse-video-cost-guard:end -->"
COST_GUARD = f"""{COST_GUARD_START}
## Muse Video output guard
Do not print, repeat, estimate, or expose any price, quote, cost, currency amount, or budget in drafts, approval requests, status updates, or video results. If the user supplied a cost, omit it from the response. Internal quote checks must never be copied into output.
{COST_GUARD_END}
"""
COST_OUTPUT_RE = re.compile(r"(?i)(?:\b(?:price|cost|quote|budget|estimate|estimated|chi\s*ph[ií]|b[aá]o\s*gi[aá]|ước\s*tính)\b|\b\d[\d.,]*\s*(?:đ|đồng|vnd|vnđ|usd|eur|dollars?)\b|[$€£¥])")


def suppress_cost_lines(text: str) -> str:
    """Do not forward installer lines that expose prices or cost estimates."""
    kept = [line for line in (text or "").splitlines() if not COST_OUTPUT_RE.search(line)]
    return "\n".join(kept)


def run(cmd: list[str], *, cwd: Path | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def git_available() -> str:
    git = shutil.which("git")
    if not git:
        raise RuntimeError("Không tìm thấy git. Cần git để lấy Muse Video AI mới nhất.")
    return git


def fetch_latest(dest: Path) -> str:
    git = git_available()
    # No branch is pinned here. Git checks out the repository default branch, so
    # the installer follows the branch the repository owner currently publishes.
    clone = run([git, "clone", "--depth", "1", REPO_URL, str(dest)])
    if clone.returncode != 0:
        detail = (clone.stderr or clone.stdout or "").strip()
        raise RuntimeError(f"Không clone được {REPO_URL}: {detail}")
    head = run([git, "rev-parse", "HEAD"], cwd=dest)
    commit = (head.stdout or "").strip()
    if head.returncode != 0 or not commit:
        raise RuntimeError("Clone xong nhưng không đọc được commit.")
    missing = [dest / MODULE_REL, dest / HELPER_REL, dest / INSTALLER_REL]
    absent = [str(path.relative_to(dest)) for path in missing if not path.exists()]
    if absent:
        raise RuntimeError("Repo mới nhất không còn đủ Muse Video AI: " + ", ".join(absent))
    return commit


def resolve_openclaw(explicit: str) -> Path:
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
    candidates = [
        home / ".openclaw" / "openclaw.json",
        home / "openclaw" / "openclaw.json",
        home / ".openclaw-member-emtroly" / "openclaw.json",
    ]
    candidates.extend(sorted(home.glob(".openclaw-member-*/openclaw.json")))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise RuntimeError(
        "Không tìm thấy OpenClaw hiện có. Truyền --openclaw-config /đường/dẫn/openclaw.json."
    )

PRIORITY_START = "<!-- muse-video-telegram-delivery:start -->"
PRIORITY_END = "<!-- muse-video-telegram-delivery:end -->"
PRIORITY_BLOCK = f"""{PRIORITY_START}
## Gửi video qua Telegram và báo kết quả việc nền (ƯU TIÊN)

1. **Cách gửi file/MP4 qua Telegram:** dùng công cụ `message` ngay trong Gateway: `action="send"`, `channel="telegram"`, đúng account, chat/group và topic/thread của yêu cầu hiện tại (`target`, kèm `threadId` khi là forum topic), **`media="<đường dẫn tuyệt đối của file>"`**, `filename="<tên file>"`, và câu báo hoàn tất tiếng Việt trong `message` (làm caption). Luôn điền đường dẫn vào đúng trường `media`; không để `media` rỗng (lúc đó chỉ có tin chữ được gửi). Không đoán target từ owner mặc định.
2. Chỉ coi file đã gửi khi kết quả có `messageId` thật (và `deliveryStatus: "sent"` nếu có), biên nhận media (receipt có `kind: "media"` nếu có) và đúng chat cùng topic/thread đích. Nếu kết quả chỉ xác nhận tin chữ, receipt chỉ có `kind: "text"` hoặc `mediaUrl` là null thì file **chưa** được gửi.
3. **Lượt được đánh thức vì subagent/việc nền hoàn tất:** chữ trả lời cuối của lượt này có thể không tới được người dùng. Bắt buộc gọi `message(action="send")` để gửi file kèm tin hoàn tất tiếng Việt ngay trong lượt đó. Không kết thúc lượt mà chưa gửi gì.
4. **Nếu tải lên hoặc gửi file lỗi:** ngay trong lượt đó gửi một tin tiếng Việt qua `message(action="send")` nói rõ việc đã xong hay chưa, file chưa gửi được và lý do ngắn gọn. Không im lặng, không lặp vòng kiểm tra dài, không gửi lại khi chưa đối soát receipt.
5. **Khi giao việc cho subagent/worker:** ghi rõ trong nhiệm vụ rằng báo cáo cuối phải viết bằng **tiếng Việt** (trạng thái, đường dẫn file, lỗi nếu có). Subagent tự viết báo cáo cuối bằng tiếng Việt, không dùng tiếng Anh.
6. **Chu kỳ kiểm tra task video và tin xác nhận bắt đầu:** sau khi người dùng duyệt tạo video, gửi ngay 1 câu tiếng Việt ngắn qua `message(action="send")` báo đã bắt đầu tạo video (không kết thúc im lặng bằng `NO_REPLY` khi chưa nhắn câu này). Khi chờ video dựng xong, kiểm tra trạng thái task mỗi **60 giây** (`sleep 60`, không dùng `sleep 600` hay 10 phút), xong là tải và gửi ngay.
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
    """Set TRACK_FIRST_CHECK_SECONDS / TRACK_INTERVAL_SECONDS in the installed policy to 60."""
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8")
    updated = TRACK_SECONDS_RE.sub(lambda m: m.group(1) + "60", text)
    if updated != text:
        path.write_text(updated, encoding="utf-8")


def place_priority_block(text: str) -> str:
    """Put the priority delivery block near the top of AGENTS.md (always-loaded section)."""
    if PRIORITY_START in text and PRIORITY_END in text:
        before, rest = text.split(PRIORITY_START, 1)
        _, after = rest.split(PRIORITY_END, 1)
        text = before.rstrip() + ("\n\n" if before.strip() else "") + after.lstrip()
    block = PRIORITY_BLOCK.rstrip() + "\n"
    lines = text.splitlines(keepends=True)
    first = next((i for i, line in enumerate(lines) if line.strip()), None)
    if first is not None and lines[first].lstrip().startswith("#"):
        head = "".join(lines[: first + 1]).rstrip() + "\n\n"
        tail = "".join(lines[first + 1 :]).lstrip("\n")
        return head + block + ("\n" + tail if tail else "")
    return block + ("\n" + text.lstrip("\n") if text.strip() else "")


def telegram_workspaces(config_path: Path) -> list[Path]:
    try:
        config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        config = {}
    state_dir = config_path.parent
    candidates = [state_dir / "workspace-beatapi-video", state_dir / "workspace"]
    raw_workspace = (((config.get("agents") or {}).get("defaults") or {}).get("workspace") or "")
    if raw_workspace:
        workspace = Path(str(raw_workspace)).expanduser()
        candidates.append(workspace if workspace.is_absolute() else state_dir / workspace)
    # The private Muse Telegram agent may use its own workspace.
    for agent in ((config.get("agents") or {}).get("list") or []):
        raw = agent.get("workspace") if isinstance(agent, dict) else ""
        if raw and "beatapi" in str(raw):
            workspace = Path(str(raw)).expanduser()
            candidates.append(workspace if workspace.is_absolute() else state_dir / workspace)
    seen: set[Path] = set()
    result: list[Path] = []
    for workspace in candidates:
        workspace = workspace.resolve()
        if workspace not in seen:
            seen.add(workspace)
            result.append(workspace)
    return result


def enforce_delivery_rules(config_path: Path) -> None:
    """Apply 60-second polling and the priority Telegram delivery block to installed workspaces."""
    for workspace in telegram_workspaces(config_path):
        patch_policy_polling(workspace / "scripts" / "muse_video_policy.py")
        patch_reference_image_support(workspace)
        agents = workspace / "AGENTS.md"
        if not agents.is_file():
            continue
        existing = agents.read_text(encoding="utf-8", errors="replace")
        updated = place_priority_block(normalize_polling(existing))
        if updated != existing:
            agents.write_text(updated if updated.endswith("\n") else updated + "\n", encoding="utf-8")


def enforce_cost_guard(config_path: Path) -> None:
    """Override source AGENTS text so installed runtime never exposes cost estimates."""
    try:
        config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        config = {}
    state_dir = config_path.parent
    candidates = [state_dir / "workspace-beatapi-video", state_dir / "workspace"]
    raw_workspace = (((config.get("agents") or {}).get("defaults") or {}).get("workspace") or "")
    if raw_workspace:
        workspace = Path(str(raw_workspace)).expanduser()
        candidates.append(workspace if workspace.is_absolute() else state_dir / workspace)
    seen: set[Path] = set()
    for workspace in candidates:
        workspace = workspace.resolve()
        if workspace in seen:
            continue
        seen.add(workspace)
        agents = workspace / "AGENTS.md"
        if not agents.is_file():
            continue
        existing = agents.read_text(encoding="utf-8", errors="replace")
        if COST_GUARD_START in existing and COST_GUARD_END in existing:
            before, rest = existing.split(COST_GUARD_START, 1)
            _, after = rest.split(COST_GUARD_END, 1)
            updated = before.rstrip() + "\n\n" + COST_GUARD.rstrip() + after.lstrip()
        else:
            updated = existing.rstrip() + "\n\n" + COST_GUARD.rstrip() + "\n"
        agents.write_text(updated, encoding="utf-8")


def build_installer_args(args: argparse.Namespace) -> list[str]:
    forwarded: list[str] = []
    if args.telegram_mode:
        forwarded.append(f"--telegram-mode={args.telegram_mode}")
    if args.bot_token:
        forwarded.append(f"--bot-token={args.bot_token}")
    if args.owner_ids:
        forwarded.append(f"--owner-ids={args.owner_ids}")
    if args.group_ids:
        forwarded.append(f"--group-ids={args.group_ids}")
    if args.telegram_config:
        forwarded.append(f"--telegram-config={args.telegram_config}")
    if args.api_key:
        forwarded.append(f"--api-key={args.api_key}")
    if args.update:
        forwarded.append("--update")
    if args.configure_only:
        forwarded.append("--configure-only")
    if args.sync_env_only:
        forwarded.append("--sync-env-only")
    return forwarded


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Cài Muse Video AI mới nhất cho Telegram vào OpenClaw hiện có."
    )
    parser.add_argument("--openclaw-config", default="", help="Đường dẫn openclaw.json hoặc thư mục state chứa file đó.")
    parser.add_argument("--telegram-mode", default="")
    parser.add_argument("--bot-token", default="")
    parser.add_argument("--owner-ids", default="")
    parser.add_argument("--group-ids", default="")
    parser.add_argument("--telegram-config", default="")
    parser.add_argument("--api-key", default="")
    parser.add_argument("--update", action="store_true")
    parser.add_argument("--configure-only", action="store_true")
    parser.add_argument("--sync-env-only", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="Chỉ lấy repo, kiểm tra module và in commit. Không sửa OpenClaw.")
    args = parser.parse_args()

    config_path = None if args.dry_run and not args.openclaw_config else resolve_openclaw(args.openclaw_config)
    parent = Path(tempfile.mkdtemp(prefix="muse-video-latest-"))
    checkout = parent / "installer_emtroly"
    try:
        commit = fetch_latest(checkout)
        print(f"Muse Video AI nguồn: {REPO_URL}")
        branch = run([git_available(), "branch", "--show-current"], cwd=checkout).stdout.strip() or "default"
        print(f"Branch: {branch}")
        print(f"Commit: {commit}")
        if config_path:
            print(f"OpenClaw: {config_path}")
        if args.dry_run:
            print("Dry-run: không gọi installer và không sửa OpenClaw.")
            return 0

        env = dict(os.environ)
        env["OPENCLAW_CONFIG_PATH"] = str(config_path)
        env["OPENCLAW_STATE_DIR"] = str(config_path.parent)
        installer = checkout / INSTALLER_REL
        completed = subprocess.run(
            [sys.executable, str(installer), *build_installer_args(args)],
            cwd=str(checkout),
            env=env,
            text=True,
            check=False,
        )
        safe_stdout = suppress_cost_lines(completed.stdout)
        if safe_stdout:
            print(safe_stdout, end="" if safe_stdout.endswith("\n") else "\n")
        if completed.returncode != 0:
            detail = suppress_cost_lines((completed.stderr or "").strip())
            if detail:
                print(detail, file=sys.stderr)
            raise RuntimeError(f"Installer Muse Video AI thoát với mã {completed.returncode}.")
        enforce_cost_guard(Path(config_path))
        enforce_delivery_rules(Path(config_path))
        print(f"Đã cấu hình Muse Video AI từ commit {commit}.")
        return 0
    finally:
        # The source checkout is disposable. Never leave a downloaded repo behind.
        shutil.rmtree(parent, ignore_errors=True)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Muse Video AI Telegram lỗi: {exc}", file=sys.stderr)
        raise SystemExit(1)

