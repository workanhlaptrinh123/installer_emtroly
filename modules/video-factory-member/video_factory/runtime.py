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


def _standalone_state_dir() -> Path:
    override = os.environ.get("EMTROLY_VIDEO_STANDALONE_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app) if local_app else (Path.home() / "AppData" / "Local")
        return base / "EmTroLy" / "Apps" / "video-factory-ai"
    return Path.home() / ".local" / "share" / "installer_emtroly" / "apps" / "video-factory-ai"


def _default_state_dir() -> Path:
    module_root = Path(__file__).resolve().parent
    if module_root.name == "video-factory" and (
        (module_root.parent / "openclaw.json").is_file()
        or (module_root / "runtime.json").is_file()
        or (module_root / "make_reel.py").is_file()
    ):
        return module_root.parent
    home = Path.home()
    if (home / "openclaw" / "openclaw.json").is_file():
        return home / "openclaw"
    standalone = _standalone_state_dir()
    if (standalone / "video-factory" / "make_reel.py").is_file():
        return standalone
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
