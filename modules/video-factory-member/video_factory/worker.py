"""Single-render worker for durable Video Factory jobs."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from job_queue import JobQueue
from runtime import RuntimePaths, runtime_from_env

try:
    from make_reel import _repair_mojibake_tree
except Exception:
    def _repair_mojibake_tree(obj):  # type: ignore[misc]
        return obj


def _script_path(paths: RuntimePaths, payload: dict) -> Path:
    payload = _repair_mojibake_tree(payload)
    script = payload.get("script")
    if script is None and payload.get("job_id") and payload.get("scenes"):
        script = payload
    if isinstance(script, dict):
        script = _repair_mojibake_tree(script)
        job_id = str(script.get("job_id") or payload.get("job_id") or "video-job")
        version = str(script.get("version") or payload.get("version") or "v1")
        target = paths.scripts_in / f"{job_id}-{version}.json"
        target.write_text(json.dumps(script, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return target
    if script:
        candidate = Path(str(script)).expanduser()
        if not candidate.is_absolute():
            candidate = paths.scripts_in / candidate
        if not candidate.is_file():
            raise FileNotFoundError(f"Video script not found: {candidate}")
        try:
            raw_doc = json.loads(candidate.read_text(encoding="utf-8-sig"))
            healed_doc = _repair_mojibake_tree(raw_doc)
            if healed_doc != raw_doc:
                candidate.write_text(json.dumps(healed_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except Exception:
            pass
        return candidate
    raise ValueError("Video job payload requires a script object or script path")


def run_job(paths: RuntimePaths, job: dict) -> dict:
    script = _script_path(paths, job["payload"])
    make_reel_py = paths.root / "make_reel.py"
    if not make_reel_py.is_file():
        fallback_py = Path(__file__).resolve().parent / "make_reel.py"
        if fallback_py.is_file():
            make_reel_py = fallback_py
    command = [sys.executable, "-X", "utf8", str(make_reel_py), "--script", str(script)]
    log_path = paths.logs / f"{job['id']}.log"
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.run(
            command,
            cwd=str(paths.root),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=int(job["payload"].get("timeout_seconds") or 1800),
        )
        log.write(process.stdout or "")
        if process.stderr:
            log.write("\n[stderr]\n" + process.stderr)
    lines = [line.strip() for line in (process.stdout or "").splitlines() if line.strip()]
    result = json.loads(lines[-1]) if lines else {"ok": False, "error": "Renderer returned no JSON"}
    if process.returncode != 0 or not result.get("ok"):
        raise RuntimeError(result.get("error") or f"Renderer exited with code {process.returncode}")
    result["log"] = str(log_path)
    return result


def run(paths: RuntimePaths, once: bool, poll_seconds: float) -> None:
    queue = JobQueue(paths.queue_db)
    while True:
        job = queue.claim_next()
        if job:
            try:
                queue.finish(job["id"], "SUCCEEDED", run_job(paths, job))
            except Exception as exc:
                queue.finish(job["id"], "FAILED", error=str(exc))
        elif once:
            return
        else:
            time.sleep(poll_seconds)


def main() -> int:
    parser = argparse.ArgumentParser(description="OpenClaw Video Factory render worker")
    parser.add_argument("--state-dir")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--poll-seconds", type=float, default=5)
    args = parser.parse_args()
    paths = RuntimePaths.from_state_dir(args.state_dir).ensure() if args.state_dir else runtime_from_env()
    run(paths, args.once, max(0.5, args.poll_seconds))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
