"""Portable multi-channel publisher adapted from social_publish_orchestrator."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .facebook import publish as publish_facebook
from .youtube import publish as publish_youtube


def load_config(root: Path) -> dict[str, Any]:
    path = root / "social_config.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8-sig"))


def publish_video(root: Path, platform: str, video_path: Path, title: str, caption: str, privacy: str = "private") -> dict:
    config = load_config(root)
    if platform == "facebook":
        return publish_facebook(video_path, title, caption, config)
    if platform == "youtube":
        youtube_cfg = config.setdefault("youtube", {})
        youtube_cfg.setdefault("privacy_status", privacy)
        return publish_youtube(video_path, title, caption, config)
    raise ValueError(f"Unsupported publishing platform: {platform}")


def main() -> int:
    parser = argparse.ArgumentParser(description="OpenClaw Video Factory social publisher")
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--platform", choices=("facebook", "youtube"), required=True)
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--title", required=True)
    parser.add_argument("--caption", default="")
    parser.add_argument("--privacy", default="private")
    args = parser.parse_args()
    try:
        result = publish_video(args.root, args.platform, args.video, args.title, args.caption or args.title, args.privacy)
    except Exception as exc:
        result = {"ok": False, "platform": args.platform, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
