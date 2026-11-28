# Xưởng Video AI runtime

The installed runtime is the bridge between the `video-creator` OpenClaw agent
and the rendering code. Telegram requests are written to a SQLite queue and a
single worker owns the render subprocess. This prevents a long HyperFrames
render from blocking the OpenClaw Gateway and makes retries idempotent.

## Commands

```powershell
python job_queue.py submit --payload .\job.json
python job_queue.py status <job-id>
python job_queue.py list
python worker.py --once
```

The installer places mutable state under the member's OpenClaw state directory.
The module repository contains code and templates only. Credentials, generated
videos, workspaces, logs, SQLite databases and customer history stay outside
Git.

The production rules from `PhongBanAI-20261125-1432` are represented by the
queue, worker boundary and the `tao-video-reel` skill. The source bundle's
machine-specific setup scripts are intentionally not copied into the module.
