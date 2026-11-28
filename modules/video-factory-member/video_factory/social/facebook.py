"""Facebook Graph API connector adapted from facebook_auto_uploader."""

from __future__ import annotations

from pathlib import Path

import requests


def publish(video_path: Path, title: str, caption: str, config: dict) -> dict:
    fb = config.get("facebook") or {}
    if not fb.get("enabled"):
        return {"ok": False, "platform": "facebook", "error": "Facebook publishing is disabled."}
    page_id = str(fb.get("page_id") or "").strip()
    token = str(fb.get("page_access_token") or "").strip()
    token_file = fb.get("page_access_token_file")
    if not token and token_file:
        token = Path(token_file).read_text(encoding="utf-8").strip()
    if not page_id or not token:
        raise RuntimeError("Missing Facebook page_id or page access token.")
    if not video_path.is_file():
        raise FileNotFoundError(f"Video not found: {video_path}")

    version = str(fb.get("graph_version") or "v21.0").strip()
    url = f"https://graph-video.facebook.com/{version}/{page_id}/videos"
    with video_path.open("rb") as media:
        response = requests.post(
            url,
            data={"access_token": token, "title": title[:255], "description": caption},
            files={"source": (video_path.name, media, "video/mp4")},
            timeout=int(fb.get("timeout_seconds") or 600),
        )
    data = response.json()
    if response.status_code >= 400 or "error" in data:
        raise RuntimeError(str(data.get("error") or response.text)[:500])
    video_id = str(data.get("id") or "")
    return {"ok": True, "platform": "facebook", "id": video_id, "url": f"https://www.facebook.com/{page_id}/videos/{video_id}"}
