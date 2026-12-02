#!/usr/bin/env python3
"""Stage the release skill for new members without changing the shared image."""

import argparse
import runpy
import shutil
from pathlib import Path


def stage(release: Path, state: Path, onboard: bool = False) -> bool:
    manager = runpy.run_path(str(release / "docker/module-manager.py"))
    profile, requested = manager["read_selection"](
        state / "modules.json", release / "modules/enabled.txt"
    )
    catalog = manager["ModuleCatalog"](
        release / "modules", release / "profiles",
        release / "native/skills", release / "native/module-skills.json"
    )
    if not onboard and not {"zalo-personal", "zalo-qr-basic"}.intersection(catalog.resolve(profile, requested)):
        return False
    staged = []
    for skill in (
        "telegram-zalo-owner-login",
        "core-openclaw-zalo",
        "openclaw-zalouser-typing-fix",
        "zalo-reliable-task-delivery",
        "openclaw-zalo-text-delivery-guard",
        "openclaw-zalo-context-rotation-70k",
        "openclaw-compaction-recovery",
    ):
        source = release / "native/skills" / skill
        if not (source / "SKILL.md").is_file():
            raise SystemExit(f"Zalo reliability skill payload is missing: {skill}")
        destination = state / "workspace/skills" / skill
        if destination.is_symlink():
            raise SystemExit(f"Redirected Zalo skill directory: {skill}")
        if onboard and skill in {"telegram-zalo-owner-login", "openclaw-zalo-text-delivery-guard",
                                 "openclaw-compaction-recovery"} and destination.exists():
            continue
        shutil.copytree(source, destination, dirs_exist_ok=True)
        staged.append(skill)
    runpy.run_path(str(release / "native/skills/core-openclaw-zalo/install-policy.py"))["persist"](state / "workspace")
    print("zalo_reliability_skills=" + ",".join(staged))
    return True


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--onboard", action="store_true", help="Stage skills for explicit Zalo onboarding")
    args = parser.parse_args()
    print("zalo_text_guard_skill=" + ("staged" if stage(args.release, args.state, args.onboard) else "not-selected"))


if __name__ == "__main__":
    main()
