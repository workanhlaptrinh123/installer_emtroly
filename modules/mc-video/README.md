# MC Video module

MC Video is an independent EmTroLy application. It has its own source project,
runtime directory, `.env`, OpenClaw plugin entry and release version. The
existing `video-factory-ai` application remains a separate product.

The pinned source archive and checksum live in `mc-video.lock.json`. The
installer downloads that archive, preserves the local `raw-editor/.env`, creates
the Python environment, installs HyperFrames, and registers the plugin in the
existing `openclaw.json` with a timestamped backup.

For local development, set `MC_VIDEO_SOURCE_DIR` to the `videoai` checkout. Set
`MC_VIDEO_SKIP_DEPENDENCIES=1` only when the target environment already has its
Python and Node dependencies.
