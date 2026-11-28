# Social connectors

This package consolidates the reusable publishing code from the three local
projects supplied for the Video Factory integration.

- `facebook.py` contains the Facebook Graph API uploader.
- `youtube.py` contains the YouTube OAuth and resumable uploader.
- `orchestrator.py` provides one stable entrypoint for either channel.

The old CSV queues, logs, OAuth tokens and `.env` files are not copied into the
module. The installed runtime stores credentials below its OpenClaw state
directory and uses `social_config.json` as a non-secret routing configuration.

```powershell
python -m social.orchestrator --root . --platform facebook --video output\job\video.mp4 --title "Tiêu đề"
python -m social.orchestrator --root . --platform youtube --video output\job\video.mp4 --title "Tiêu đề" --privacy private
```
