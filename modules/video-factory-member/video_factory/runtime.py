"""Path and configuration helpers for the installed Video Factory runtime."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RuntimePaths:
    """All mutable files live below the member's OpenClaw state directory."""

    state_dir: Path
    root: Path
    scripts_in: Path
    workspaces: Path
    output: Path
    secrets: Path
    jobs: Path
    logs: Path
    queue_db: Path
    config_file: Path

    @classmethod
    def from_state_dir(cls, state_dir: str | os.PathLike[str]) -> "RuntimePaths":
        state = Path(state_dir).expanduser().resolve()
        # Heal common agent path confusion when workspace/.openclaw or workspace is passed as --state-dir
        if not (state / "openclaw.json").is_file() and not (state / "video-factory" / "make_reel.py").is_file():
            for ancestor in (state.parent, state.parent.parent):
                if (ancestor / "openclaw.json").is_file() and (ancestor / "video-factory" / "make_reel.py").is_file():
                    state = ancestor
                    break
        root = state / "video-factory"
        return cls(
            state_dir=state,
            root=root,
            scripts_in=root / "scripts_in",
            workspaces=root / "workspaces",
            output=root / "output",
            secrets=root / "secrets",
            jobs=root / "jobs",
            logs=root / "logs",
            queue_db=root / "jobs" / "queue.sqlite3",
            config_file=root / "runtime.json",
        )

    def ensure(self) -> "RuntimePaths":
        for path in (
            self.root,
            self.scripts_in,
            self.workspaces,
            self.output,
            self.secrets,
            self.jobs,
            self.logs,
        ):
            path.mkdir(parents=True, exist_ok=True)
        return self

    def write_default_config(self) -> None:
        if self.config_file.exists():
            return
        self.config_file.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "queue": {"max_retries": 2, "poll_seconds": 5},
                    "delivery": {"stage_outbound": True},
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )


def _default_state_dir() -> Path:
    module_root = Path(__file__).resolve().parent
    if module_root.name == "video-factory" and (module_root.parent / "openclaw.json").is_file():
        return module_root.parent
    home = Path.home()
    if (home / "openclaw" / "openclaw.json").is_file():
        return home / "openclaw"
    return home / ".openclaw"


def runtime_from_env() -> RuntimePaths:
    """Resolve the same state directory used by the OpenClaw instance."""

    state_dir = os.environ.get("OPENCLAW_STATE_DIR")
    if not state_dir:
        state_dir = os.environ.get("OPENCLAW_ROOT")
    if not state_dir:
        state_dir = str(_default_state_dir())
    paths = RuntimePaths.from_state_dir(state_dir).ensure()
    paths.write_default_config()
    return paths
