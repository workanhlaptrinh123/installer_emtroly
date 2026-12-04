"""Create a fresh per-user installation without changing existing instances."""

import json
import os
from pathlib import Path

from configuration import create_config
from settings import validate


def _write_private(path, content):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        stream.write(content)


def initialize(settings, home, port):
    values = validate(settings)
    home = Path(home)
    if not home.is_absolute() or home.resolve() != home or home != Path.home().resolve() or not home.is_dir():
        raise ValueError("Current user's resolved home directory is required")
    root = home / (".openclaw-member-" + values["member"])
    if root.exists() or root.is_symlink():
        raise FileExistsError("Instance already exists; it was not changed")
    document = create_config(values, root, port)
    root.mkdir(mode=0o700)
    workspace = root / "workspace"
    workspace.mkdir(mode=0o700)
    _write_private(root / "telegram.token", values["telegram_token"] + "\n")
    _write_private(root / "member-provider.secret", values["ai_api_key"] + "\n")
    _write_private(root / "openclaw.json", json.dumps(document, ensure_ascii=False, indent=2) + "\n")
    assistant_name = values.get("assistant_name", "Em Trợ Lý")
    audience = values.get("audience", "")
    addressing = values.get("addressing", "")
    style = values.get("style", "")
    profile_md = (
        f"# Ho so tro ly\n\n"
        f"Ten tro ly: {assistant_name}\n\n"
        f"Doi tuong phuc vu: {audience}\n\n"
        f"Cach xung ho: {addressing}\n\n"
        f"Phong cach tra loi: {style}\n"
    )
    _write_private(workspace / "CUSTOMER_PROFILE.md", profile_md)
    agents_md = (
        "Read CUSTOMER_PROFILE.md and follow the assistant name, audience, addressing and response style.\n\n"
        "<!-- emtroly-video-script-approval:start -->\n"
        "## Quy tắc bắt buộc khi tạo video (Duyệt kịch bản đúng 1 lần trước khi dựng)\n"
        "- Với MỌI yêu cầu tạo video mới (Xưởng Video AI, MC Video, OpenMontageInc Video): "
        "Lượt 1 chỉ lên kịch bản nháp (`--draft-only` / `--draft` / `--plan-only`) để gửi người dùng duyệt đúng 1 lần trước (chưa sinh ảnh/render). "
        "Lượt 2 khi người dùng nhắn “Duyệt” / “OK” / “Làm đi”, truyền `--approved` và chạy trọn gói đến khi gửi xong MP4 mà không hỏi lần 2.\n"
        "<!-- emtroly-video-script-approval:end -->\n"
    )
    _write_private(workspace / "AGENTS.md", agents_md)
    return root
