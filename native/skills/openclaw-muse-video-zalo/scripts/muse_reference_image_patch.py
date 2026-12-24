#!/usr/bin/env python3
"""Apply the Muse reference-image (--image) support to an installed Muse Video runtime.

Patches scripts/muse_video_client.py, scripts/muse_video_policy.py and AGENTS.md in a workspace.
Idempotent: re-running does not duplicate changes.
"""
from __future__ import annotations

import sys
from pathlib import Path

# ---- from patch_client.py ----
"""Patch muse_video_client.py to support --image reference images (local upload or https URL)."""

MARK = "# cv64-reference-image-support"

HELPERS = '''
__MARK__
REFERENCE_UPLOAD_PATH = "/videos/reference-images"
MAX_REFERENCE_IMAGES = 5
MAX_REFERENCE_IMAGE_BYTES = 10 * 1024 * 1024
REFERENCE_IMAGE_HINT = (
    "Use the supplied reference image(s) as the exact visual reference for the person/avatar, "
    "face, logo and brand; keep them faithful to the reference image."
)


def _sniff_image_mime(data: bytes) -> str:
    if data[:3] == bytes([0xFF, 0xD8, 0xFF]):
        return "image/jpeg"
    if data[:8] == bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def upload_reference_image(source: str) -> dict[str, Any]:
    """Upload a local image file to Token Codex and return the temporary public HTTPS URL."""
    path = Path(str(source or "").strip()).expanduser()
    if not path.is_file():
        raise MuseVideoError(f"Không thấy tệp ảnh tham chiếu: {path}", status="BLOCKED")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise MuseVideoError(f"Không đọc được tệp ảnh tham chiếu {path}: {exc}", status="BLOCKED") from None
    if not data:
        raise MuseVideoError(f"Tệp ảnh tham chiếu trống: {path}", status="BLOCKED")
    if len(data) > MAX_REFERENCE_IMAGE_BYTES:
        raise MuseVideoError(f"Ảnh tham chiếu tối đa 10 MB: {path}", status="BLOCKED")
    mime = _sniff_image_mime(data)
    if not mime:
        raise MuseVideoError(f"Ảnh tham chiếu chỉ nhận JPEG, PNG hoặc WebP: {path}", status="BLOCKED")
    ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[mime]
    boundary = "----MuseRef" + uuid.uuid4().hex
    safe_name = "reference." + ext
    crlf = chr(13) + chr(10)
    body = (
        f"--{boundary}" + crlf
        + f'Content-Disposition: form-data; name="file"; filename="{safe_name}"' + crlf
        + f"Content-Type: {mime}" + crlf + crlf
    ).encode("utf-8") + data + (crlf + f"--{boundary}--" + crlf).encode("utf-8")
    req = Request(
        API_BASE + REFERENCE_UPLOAD_PATH,
        data=body,
        method="POST",
        headers={
            "Accept": "application/json",
            "Authorization": f"Bearer {read_api_key()}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
    )
    try:
        with urlopen(req, timeout=120) as resp:
            raw = resp.read().decode("utf-8")
    except HTTPError as exc:
        detail = redact_secrets(exc.read().decode("utf-8", errors="replace")[:500])
        raise MuseVideoError(f"Tải ảnh tham chiếu lên thất bại, HTTP {exc.code}: {detail}", status="BLOCKED") from None
    except URLError as exc:
        raise MuseVideoError(f"Không kết nối được Token Codex để tải ảnh: {exc.reason}", status="BLOCKED") from None
    try:
        parsed = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        raise MuseVideoError("Token Codex trả về dữ liệu không phải JSON khi tải ảnh.", status="BLOCKED") from None
    url = str(parsed.get("url") or "") if isinstance(parsed, dict) else ""
    if not url.startswith("https://"):
        raise MuseVideoError("Token Codex không trả URL https cho ảnh tham chiếu.", status="BLOCKED")
    return {
        "ok": True,
        "source": str(path),
        "url": url,
        "content_type": parsed.get("content_type"),
        "size_bytes": parsed.get("size_bytes"),
        "expires_in_seconds": parsed.get("expires_in_seconds"),
    }


def resolve_reference_images(images: list[str] | None) -> list[dict[str, Any]]:
    items = [str(x or "").strip() for x in (images or []) if str(x or "").strip()]
    if len(items) > MAX_REFERENCE_IMAGES:
        raise MuseVideoError(f"Chỉ gửi tối đa {MAX_REFERENCE_IMAGES} ảnh tham chiếu.", status="BLOCKED")
    resolved = []
    for item in items:
        if item.startswith("https://"):
            resolved.append({"source": item, "url": item, "uploaded": False})
        elif item.startswith(("http://", "data:", "file://")):
            raise MuseVideoError(
                f"Ảnh tham chiếu phải là đường dẫn tệp trên máy hoặc URL https://: {item[:80]}", status="BLOCKED"
            )
        else:
            up = upload_reference_image(item)
            resolved.append({"source": up["source"], "url": up["url"], "uploaded": True})
    return resolved


def compose_prompt(
    prompt: str,
    user_request: str = "",
    approved_dialogue: str = "",
    *,
    has_reference_images: bool = False,
) -> str:
    """Keep the caller's --prompt. Only fall back to the generic default visual template when no reference image is used."""
    prompt = (prompt or "").strip()
    user_request = (user_request or "").strip()
    approved_dialogue = (approved_dialogue or "").strip()
    if not user_request and not approved_dialogue:
        return prompt
    from muse_video_policy import mentions_reference_image

    if has_reference_images or mentions_reference_image(" ".join([prompt, user_request])):
        parts = [prompt] if prompt else []
        if user_request and user_request not in prompt:
            parts.append("Yêu cầu của người dùng: " + user_request)
        if has_reference_images and "reference image" not in prompt.lower() and "ảnh tham chiếu" not in prompt.lower():
            parts.append(REFERENCE_IMAGE_HINT)
        if approved_dialogue and approved_dialogue not in prompt:
            parts.append("Lời thoại: " + approved_dialogue)
        return " ".join(parts).strip()
    return default_visual_prompt(user_request or prompt, approved_dialogue)

'''


def patch_client(path: Path) -> str:
    s = path.read_text(encoding="utf-8")
    if MARK in s:
        return "already"
    # helpers before create_task
    anchor = "\ndef create_task(\n"
    assert s.count(anchor) == 1, "create_task anchor"
    s = s.replace(anchor, "\n" + HELPERS.replace("__MARK__", MARK) + anchor, 1)

    old_sig = "    audio_prompt: str | None = None,\n    idempotency_key: str | None = None,\n) -> dict[str, Any]:\n    built = build_create_payload("
    assert s.count(old_sig) == 1, "sig"
    s = s.replace(old_sig, "    audio_prompt: str | None = None,\n    idempotency_key: str | None = None,\n    images: list[str] | None = None,\n) -> dict[str, Any]:\n    built = build_create_payload(", 1)

    old_model = "    quote = quote_task(payload)\n    response = _request(\"POST\", CREATE_PATH"
    assert s.count(old_model) == 1, "quote anchor"
    s = s.replace(old_model, "    reference_images = resolve_reference_images(images)\n    if reference_images:\n        payload[\"images\"] = [item[\"url\"] for item in reference_images]\n    quote = quote_task(payload)\n    response = _request(\"POST\", CREATE_PATH", 1)

    old_ret = '        "payload": payload,\n        "quote": quote,'
    assert s.count(old_ret) == 1, "ret"
    s = s.replace(old_ret, '        "payload": payload,\n        "reference_images": reference_images,\n        "quote": quote,', 1)

    old_arg = '    create.add_argument("--idempotency-key")\n'
    assert s.count(old_arg) == 1, "arg"
    s = s.replace(old_arg, old_arg + '    create.add_argument(\n        "--image",\n        "--reference-image",\n        dest="images",\n        action="append",\n        default=[],\n        metavar="FILE_OR_HTTPS_URL",\n        help="Reference image (avatar/logo): local file path or https:// URL. Repeat for up to 5 images.",\n    )\n\n    upload = sub.add_parser("upload-image", help="Upload a local reference image and print its temporary public https URL.")\n    upload.add_argument("--file", required=True)\n', 1)

    old_prompt = '''            prompt = args.prompt
            if args.user_request or args.approved_dialogue:
                prompt = default_visual_prompt(args.user_request or args.prompt, args.approved_dialogue)
'''
    assert s.count(old_prompt) == 1, "prompt block"
    s = s.replace(old_prompt, '''            prompt = compose_prompt(
                args.prompt,
                args.user_request,
                args.approved_dialogue,
                has_reference_images=bool(args.images),
            )
''', 1)

    old_call = "                audio_prompt=args.audio_prompt,\n                idempotency_key=args.idempotency_key,\n            )"
    assert s.count(old_call) == 1, "call"
    s = s.replace(old_call, "                audio_prompt=args.audio_prompt,\n                idempotency_key=args.idempotency_key,\n                images=args.images,\n            )", 1)

    old_quote = '        if args.command == "quote":'
    assert s.count(old_quote) == 1
    s = s.replace(old_quote, '        if args.command == "upload-image":\n            _print(upload_reference_image(args.file))\n            return 0\n' + old_quote, 1)

    path.write_text(s, encoding="utf-8")
    return "patched"



# ---- from patch_policy.py ----
"""Patch muse_video_policy.py: add mentions_reference_image() helper."""

MARK = "# cv64-reference-image-support"

POLICY_BLOCK = '''

__MARK__
REFERENCE_IMAGE_KEYWORDS = (
    "avatar",
    "anh tham chieu",
    "hinh tham chieu",
    "anh goc",
    "reference image",
    "anh gui",
    "hinh gui",
    "logo",
    "thuong hieu",
    "giong hinh",
    "nhu trong hinh",
    "giong anh",
    "nhu anh",
)


def mentions_reference_image(text: str) -> bool:
    """True when the request asks to use an avatar/logo/reference image supplied by the user."""
    folded = fold_vi(text or "")
    return any(keyword in folded for keyword in REFERENCE_IMAGE_KEYWORDS)
'''


def patch_policy(path: Path) -> str:
    s = path.read_text(encoding="utf-8")
    if MARK in s:
        return "already"
    anchor = "\ndef classify_publish_command("
    if s.count(anchor) != 1:
        anchor = "\ndef fold_vi("
    assert s.count(anchor) == 1, "anchor"
    s = s.replace(anchor, POLICY_BLOCK.replace("__MARK__", MARK) + anchor, 1)
    path.write_text(s, encoding="utf-8")
    return "patched"



# ---- from patch_agents.py ----
"""Insert the Muse reference-image rule block at the top of AGENTS.md (idempotent)."""

START = "<!-- cv64-muse-reference-image:start -->"
END = "<!-- cv64-muse-reference-image:end -->"

LINES = [
    "## Muse Video — ảnh tham chiếu (avatar/logo/ảnh mẫu) — BẮT BUỘC",
    "",
    "- Khi người dùng gửi hoặc chỉ định ảnh avatar, chân dung, logo, thương hiệu hoặc ảnh tham chiếu để đưa vào video, PHẢI truyền ảnh đó vào task bằng lệnh create của scripts/muse_video_client.py kèm --image \"<đường dẫn tệp ảnh trên máy hoặc URL https://>\". Lặp lại --image cho nhiều ảnh (tối đa 5). Ảnh trên máy được tự tải lên và đổi thành URL https tạm thời (hạn 24 giờ).",
    "- Ảnh người dùng gửi qua Zalo/Telegram thường được lưu ở /root/.openclaw/media/inbound/ hoặc media/inbound/ trong workspace; dùng đường dẫn tệp đó. Không dùng link Telegram (chứa token bot).",
    "- Giữ nguyên --prompt mô tả cảnh có dùng ảnh tham chiếu (ví dụ: giữ đúng khuôn mặt/avatar và logo như ảnh tham chiếu). Khi có --image, hoặc yêu cầu nhắc avatar/logo/ảnh tham chiếu, client không thay prompt bằng mẫu mặc định \"không chữ, logo\".",
    "- Chỉ xác nhận với người dùng là video đã dùng ảnh của họ sau khi kết quả lệnh create có payload.images chứa URL ảnh. Nếu create --image báo lỗi, báo ngay lỗi đó cho người dùng bằng tiếng Việt; KHÔNG tạo video không có ảnh rồi nói là đã dùng ảnh.",
    "- Ảnh tham chiếu giúp AI bám theo nhưng không bảo đảm giống 100%. Khi người dùng cần mặt/logo giống hệt ảnh gốc, ghép chính ảnh gốc (và logo/chữ thương hiệu) vào đoạn kết bằng ffmpeg (overlay/card cuối video), rồi kiểm tra khung hình cuối trước khi gửi.",
]
AGENTS_BLOCK = START + "\n" + "\n".join(LINES) + "\n" + END + "\n\n"


def patch_agents(path):
    s = path.read_text(encoding="utf-8")
    if START in s and END in s:
        a = s.index(START)
        b = s.index(END) + len(END)
        s = s[:a] + s[b:].lstrip("\n")
        result = "replaced"
    else:
        result = "inserted"
    path.write_text(AGENTS_BLOCK + s, encoding="utf-8")
    return result




def patch_workspace(workspace: Path) -> list[str]:
    results = []
    scripts = workspace / "scripts"
    client = scripts / "muse_video_client.py"
    policy = scripts / "muse_video_policy.py"
    agents = workspace / "AGENTS.md"
    if client.is_file():
        results.append(f"{client}: {patch_client(client)}")
    if policy.is_file():
        results.append(f"{policy}: {patch_policy(policy)}")
    if agents.is_file():
        results.append(f"{agents}: {patch_agents(agents)}")
    return results


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        for line in patch_workspace(Path(arg)):
            print(line)
