#!/usr/bin/env python3
"""Token Codex REST client for Muse Video 2. Reads TOKEN_CODEX_API_KEY from the environment only."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import uuid

from muse_video_policy import (
    API_BASE,
    API_KEY_ENV,
    CREATE_PATH,
    MODEL,
    QUOTE_PATH,
    STATUS_PATH,
    build_create_payload,
    build_quote_payload,
    default_visual_prompt,
    redact_secrets,
    sha256_file,
)


class MuseVideoError(RuntimeError):
    def __init__(self, message: str, *, status: str = "BLOCKED", retryable: bool = False):
        super().__init__(redact_secrets(message))
        self.status = status
        self.retryable = retryable


def _key_from_env_file(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return ""
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        if name.strip() != API_KEY_ENV:
            continue
        key = value.strip().strip('"').strip("'")
        if key.lower().startswith("bearer "):
            key = key[7:].strip()
        return key
    return ""


def read_api_key() -> str:
    key = (os.environ.get(API_KEY_ENV) or "").strip()
    if key.lower().startswith("bearer "):
        key = key[7:].strip()
    if not key:
        state_dir = (os.environ.get("OPENCLAW_STATE_DIR") or "").strip()
        candidates = []
        if state_dir:
            candidates.append(Path(state_dir) / ".env")
        candidates.append(Path.cwd() / ".env")
        for candidate in candidates:
            key = _key_from_env_file(candidate)
            if key:
                break
    if not key:
        raise MuseVideoError("Thiếu TOKEN_CODEX_API_KEY trong biến bảo mật.", status="BLOCKED")
    return key


def _parse_error_retryable(raw: str) -> bool:
    try:
        parsed = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return False
    if not isinstance(parsed, dict):
        return False
    error = parsed.get("error") if isinstance(parsed.get("error"), dict) else {}
    if "retryable" in error:
        return bool(error.get("retryable"))
    if "retryable" in parsed:
        return bool(parsed.get("retryable"))
    return False


def _request(
    method: str,
    path: str,
    *,
    body: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    require_key: bool = True,
) -> dict[str, Any]:
    headers = {"Accept": "application/json"}
    if require_key:
        headers["Authorization"] = f"Bearer {read_api_key()}"
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    req = Request(API_BASE + path, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=60) as resp:
            raw = resp.read().decode("utf-8")
    except HTTPError as exc:
        detail = redact_secrets(exc.read().decode("utf-8", errors="replace")[:500])
        raise MuseVideoError(
            f"Token Codex HTTP {exc.code}: {detail}",
            status="BLOCKED",
            retryable=_parse_error_retryable(detail),
        ) from None
    except URLError as exc:
        raise MuseVideoError(f"Không kết nối được Token Codex: {exc.reason}", status="BLOCKED", retryable=False) from None
    try:
        parsed = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        raise MuseVideoError("Token Codex trả về dữ liệu không phải JSON.", status="BLOCKED") from None
    if not isinstance(parsed, dict):
        raise MuseVideoError("Token Codex trả về JSON không hợp lệ.", status="BLOCKED")
    return parsed


def media_url_from_task(task: dict[str, Any]) -> str:
    output = task.get("output") if isinstance(task.get("output"), dict) else {}
    url = str(output.get("url") or "")
    if url.startswith(("http://", "https://")):
        return url
    media = output.get("media")
    if isinstance(media, list):
        for item in media:
            if isinstance(item, dict) and str(item.get("url") or "").startswith(("http://", "https://")):
                return str(item["url"])
            if isinstance(item, str) and item.startswith(("http://", "https://")):
                return item
    return ""


def quote_task(payload: dict[str, Any]) -> dict[str, Any]:
    response = _request("POST", QUOTE_PATH, body=build_quote_payload(payload))
    return {
        "ok": True,
        "model": response.get("model") or MODEL,
        "duration": response.get("duration"),
        "resolution": response.get("resolution"),
        "aspect_ratio": response.get("aspect_ratio"),
        "video_credits": response.get("video_credits"),
        "estimated_vnd": response.get("estimated_vnd"),
        "auto_refund_on_failure": bool(response.get("auto_refund_on_failure")),
    }



# cv64-reference-image-support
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


def create_task(
    prompt: str,
    *,
    duration: int | None = None,
    match_voice_length: bool = False,
    voice_seconds: int | None = None,
    aspect_ratio: str | None = None,
    audio_prompt: str | None = None,
    idempotency_key: str | None = None,
    images: list[str] | None = None,
) -> dict[str, Any]:
    built = build_create_payload(
        prompt,
        duration=duration,
        match_voice_length=match_voice_length,
        voice_seconds=voice_seconds,
        aspect_ratio=aspect_ratio,
        audio_prompt=audio_prompt,
    )
    if not built.get("ok"):
        raise MuseVideoError(str(built.get("error") or "Không tạo được payload Muse."), status="BLOCKED")
    payload = built["payload"]
    if payload.get("model") != MODEL:
        raise MuseVideoError("Chỉ được gọi model muse-2.", status="BLOCKED")
    reference_images = resolve_reference_images(images)
    if reference_images:
        payload["images"] = [item["url"] for item in reference_images]
    quote = quote_task(payload)
    response = _request("POST", CREATE_PATH, body=payload, idempotency_key=idempotency_key or str(uuid.uuid4()))
    data = response.get("data") if isinstance(response.get("data"), dict) else response
    task_id = str(data.get("id") or data.get("task_id") or "").strip()
    if not task_id:
        raise MuseVideoError("Token Codex không trả mã task.", status="BLOCKED")
    return {
        "ok": True,
        "task_id": task_id,
        "payload": payload,
        "reference_images": reference_images,
        "quote": quote,
        "raw": {"id": task_id, "status": data.get("status"), "poll_after_seconds": data.get("poll_after_seconds")},
    }


def get_task(task_id: str) -> dict[str, Any]:
    task_id = (task_id or "").strip()
    if not task_id:
        raise MuseVideoError("Thiếu mã task.", status="BLOCKED")
    response = _request("GET", STATUS_PATH.format(task_id=task_id))
    data = response.get("data") if isinstance(response.get("data"), dict) else response
    error = data.get("error") if isinstance(data.get("error"), dict) else {}
    retryable = data.get("retryable")
    if retryable is None:
        retryable = error.get("retryable")
    return {
        "ok": True,
        "task_id": task_id,
        "status": str(data.get("status") or ""),
        "retryable": bool(retryable),
        "error_code": data.get("error_code") or error.get("code"),
        "error_message": data.get("error_message") or error.get("message"),
        "output": data.get("output") or {},
        "media_url": media_url_from_task(data),
        "poll_after_seconds": data.get("poll_after_seconds"),
        "duration_seconds": data.get("duration") or (data.get("usage") or {}).get("billable_duration_seconds"),
    }


def download_mp4(url: str, dest: Path) -> dict[str, Any]:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = Request(url, method="GET")
    try:
        with urlopen(req, timeout=120) as resp:
            blob = resp.read()
    except (HTTPError, URLError) as exc:
        raise MuseVideoError(f"Không tải được MP4: {exc}", status="BLOCKED") from None
    if len(blob) < 10_000 or blob[4:8] != b"ftyp":
        raise MuseVideoError("Tệp tải về không phải MP4 hợp lệ.", status="BLOCKED")
    dest.write_bytes(blob)
    return {
        "ok": True,
        "path": str(dest),
        "size_bytes": dest.stat().st_size,
        "sha256": sha256_file(dest),
    }


def _print(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Muse Video 2 REST helper. Reads TOKEN_CODEX_API_KEY from the environment.")
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create")
    create.add_argument("--prompt", required=True)
    create.add_argument("--user-request", default="")
    create.add_argument("--approved-dialogue", default="")
    create.add_argument("--duration", type=int)
    create.add_argument("--aspect-ratio", default="")
    create.add_argument("--match-voice-length", action="store_true")
    create.add_argument("--voice-seconds", type=int)
    create.add_argument("--audio-prompt")
    create.add_argument("--idempotency-key")
    create.add_argument(
        "--image",
        "--reference-image",
        dest="images",
        action="append",
        default=[],
        metavar="FILE_OR_HTTPS_URL",
        help="Reference image (avatar/logo): local file path or https:// URL. Repeat for up to 5 images.",
    )

    upload = sub.add_parser("upload-image", help="Upload a local reference image and print its temporary public https URL.")
    upload.add_argument("--file", required=True)

    quote = sub.add_parser("quote")
    quote.add_argument("--duration", type=int)
    quote.add_argument("--aspect-ratio", default="")

    status = sub.add_parser("status")
    status.add_argument("--task-id", required=True)

    download = sub.add_parser("download")
    download.add_argument("--url", required=True)
    download.add_argument("--dest", required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == "create":
            prompt = compose_prompt(
                args.prompt,
                args.user_request,
                args.approved_dialogue,
                has_reference_images=bool(args.images),
            )
            result = create_task(
                prompt,
                duration=args.duration,
                match_voice_length=args.match_voice_length,
                voice_seconds=args.voice_seconds,
                aspect_ratio=args.aspect_ratio or None,
                audio_prompt=args.audio_prompt,
                idempotency_key=args.idempotency_key,
                images=args.images,
            )
            _print(result)
            return 0
        if args.command == "upload-image":
            _print(upload_reference_image(args.file))
            return 0
        if args.command == "quote":
            built = build_create_payload("quote", duration=args.duration, aspect_ratio=args.aspect_ratio or None)
            if not built.get("ok"):
                raise MuseVideoError(str(built.get("error") or "Không tạo được báo giá."), status="BLOCKED")
            _print(quote_task(built["payload"]))
            return 0
        if args.command == "status":
            _print(get_task(args.task_id))
            return 0
        _print(download_mp4(args.url, Path(args.dest)))
        return 0
    except MuseVideoError as exc:
        _print({"ok": False, "status": exc.status, "retryable": exc.retryable, "error": str(exc)})
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
