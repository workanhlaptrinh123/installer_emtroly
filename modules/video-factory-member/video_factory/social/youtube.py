"""YouTube Data API connector adapted from youtube_auto_uploader."""

from __future__ import annotations

from pathlib import Path


def publish(video_path: Path, title: str, description: str, config: dict) -> dict:
    yt = config.get("youtube") or {}
    if not yt.get("enabled"):
        return {"ok": False, "platform": "youtube", "error": "YouTube publishing is disabled."}
    if not video_path.is_file():
        raise FileNotFoundError(f"Video not found: {video_path}")

    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    scopes = ["https://www.googleapis.com/auth/youtube.upload"]
    token_file = Path(str(yt.get("token_file") or "")).expanduser()
    client_id = str(yt.get("client_id") or "").strip()
    client_secret = str(yt.get("client_secret") or "").strip()
    client_config_file = yt.get("client_config_file")
    if client_config_file and Path(client_config_file).is_file():
        client_cfg = __import__("json").loads(Path(client_config_file).read_text(encoding="utf-8-sig"))
        client_id = client_id or str(client_cfg.get("client_id") or "").strip()
        client_secret = client_secret or str(client_cfg.get("client_secret") or "").strip()
    if not token_file.is_file():
        raise RuntimeError("YouTube OAuth token is missing. Complete the account connection first.")
    credentials = Credentials.from_authorized_user_file(str(token_file), scopes)
    if credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
        token_file.write_text(credentials.to_json(), encoding="utf-8")
    if not credentials.valid:
        raise RuntimeError("YouTube OAuth token is expired or invalid.")
    youtube = build("youtube", "v3", credentials=credentials)
    privacy = str(yt.get("privacy_status") or "private").strip()
    body = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "tags": yt.get("default_tags") or [],
            "categoryId": str(yt.get("category_id") or "22"),
        },
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
    }
    media = MediaFileUpload(str(video_path), chunksize=-1, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        _, response = request.next_chunk()
    video_id = response.get("id") if response else ""
    if not video_id:
        raise RuntimeError(f"YouTube did not return a video ID: {response}")
    return {"ok": True, "platform": "youtube", "id": video_id, "url": f"https://youtube.com/watch?v={video_id}"}
