# MC Video module

MC Video is an independent EmTroLy application. It has its own source project,
runtime directory, `.env`, OpenClaw plugin entry and release version. The
existing `video-factory-ai` application remains a separate product.

The pinned source archive and checksum live in `mc-video.lock.json`. A normal
installation downloads that archive, preserves the local `raw-editor/.env`,
creates the Python environment, installs HyperFrames, and registers the plugin in
the existing `openclaw.json` with a timestamped backup. The app-store button
`Cập nhật từ GitHub` checks the separate `workanhlaptrinh123/videoai` repository,
selects the newest `vYYYY.MM.DD[.N]` release or packaged MC Video asset, checks
the source archive structure, and then updates the same runtime directory.
Restart any running Raw Editor and OpenClaw Gateway after the upgrade so they
load the new code.

Whenever `modules/mc-video/overlays/` or `modules/mc-video/skills/mc-video/SKILL.md`
is updated and shipped via `team_git.py ship`, those changes are automatically
synced to `workanhlaptrinh123/videoai` (`main`), triggering a new dated release.

In the EmTroLy app store, select **MC Video** for the VideoAI presenter,
Piper Quang Huy, Be Vietnam Pro SemiBold, and illustrated cutaways. The optional
Pexels key enables stock cutaways. To animate the presenter, install the local
Ditto runtime as described in the installed `raw-editor/README.md`, or point
`PBAI_PRESENTER_RUNTIME` in `raw-editor/.env` to an existing runtime.

For local development, set `MC_VIDEO_SOURCE_DIR` to the `videoai` checkout. Set
`MC_VIDEO_SKIP_DEPENDENCIES=1` only when the target environment already has its
Python and Node dependencies.
