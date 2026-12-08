# -*- coding: utf-8 -*-
"""Adopt a pre-installed standalone Video Factory into a newly installed OpenClaw root."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from install_engine import (
    _find_python312,
    _venv_python_path,
    migrate_standalone_to_openclaw_dir,
    skill_src,
)
from openclaw_detect import standalone_state_dir
from openclaw_merge import _load_shared_telegram_access, merge_openclaw_config


def _extract_owners_and_groups(cfg: dict) -> tuple[list[str], list[str]]:
    owners: list[str] = []
    groups: list[str] = []
    for item in (cfg.get("commands") or {}).get("ownerAllowFrom") or []:
        s = str(item).strip()
        if s.startswith("telegram:"):
            val = s.split(":", 1)[1].strip()
            if val and val not in owners:
                owners.append(val)
    tg = (cfg.get("channels") or {}).get("telegram") or {}
    for item in tg.get("allowFrom") or []:
        val = str(item).strip()
        if val and val != "*" and val not in owners:
            owners.append(val)
    for acc in (tg.get("accounts") or {}).values():
        if not isinstance(acc, dict):
            continue
        for gid in (acc.get("groups") or {}).keys():
            g = str(gid).strip()
            if g.startswith("-") and g not in groups:
                groups.append(g)
    return owners, groups


def adopt(openclaw_root: Path) -> bool:
    cfg_path = openclaw_root / "openclaw.json"
    if not cfg_path.is_file():
        return False
    sa_dir = standalone_state_dir()
    sa_vf = sa_dir / "video-factory"
    dst_vf = openclaw_root / "video-factory"
    if not (sa_vf / "make_reel.py").is_file() or (dst_vf / "make_reel.py").is_file():
        return False

    logs: list[str] = []
    if not migrate_standalone_to_openclaw_dir(sa_dir, openclaw_root, logs.append):
        return False

    # Verify or repair relocated .venv python interpreter
    venv_py = _venv_python_path(dst_vf)
    if venv_py.is_file():
        probe = subprocess.run(
            [str(venv_py), "-c", "import sys"],
            capture_output=True,
            timeout=15,
            stdin=subprocess.DEVNULL,
        )
        if probe.returncode != 0:
            base_py = _find_python312()
            if base_py:
                subprocess.run([base_py, "-m", "venv", "--upgrade", str(dst_vf / ".venv")], capture_output=True, timeout=120)

    vta_fs = _load_shared_telegram_access()

    # Render skills pointing to the canonical OpenClaw video-factory path
    def render_tpl(src_file: Path, dst_file: Path) -> None:
        if not src_file.is_file():
            return
        txt = src_file.read_text(encoding="utf-8")
        txt = txt.replace("{{VIDEO_FACTORY_DIR}}", str(dst_vf)).replace("{{OPENCLAW_STATE_DIR}}", str(openclaw_root))
        vta_fs.write_text_resilient(dst_file, txt)

    src_sk = skill_src()
    render_tpl(src_sk / "SKILL.md", openclaw_root / "workspace" / "skills" / "tao-video-reel" / "SKILL.md")
    pro_sk = Path(__file__).resolve().parent.parent / "skills" / "xuong-video-ai-pro" / "SKILL.md"
    if pro_sk.is_file():
        render_tpl(pro_sk, openclaw_root / "workspace" / "skills" / "xuong-video-ai-pro" / "SKILL.md")
        src_ex = pro_sk.parent / "examples"
        if src_ex.is_dir():
            vta_fs.copy_tree_resilient(src_ex, openclaw_root / "workspace" / "skills" / "xuong-video-ai-pro" / "examples")

    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    oc_owners, oc_groups = _extract_owners_and_groups(cfg)
    tg_meta_file = dst_vf / "config" / "telegram.json"
    saved_meta = {}
    if tg_meta_file.is_file():
        try:
            saved_meta = json.loads(tg_meta_file.read_text(encoding="utf-8-sig"))
        except Exception:
            saved_meta = {}

    merged_owners = list(dict.fromkeys([*oc_owners, *[str(x).strip() for x in (saved_meta.get("owner_ids") or []) if str(x).strip()]]))
    merged_groups = list(dict.fromkeys([*oc_groups, *[str(x).strip() for x in (saved_meta.get("group_ids") or []) if str(x).strip()]]))

    sa_sep_tok_file = sa_dir / "telegram-video.token"
    main_tok_file = openclaw_root / "telegram.token"
    sep_tok = sa_sep_tok_file.read_text(encoding="utf-8-sig").strip() if sa_sep_tok_file.is_file() else ""
    main_tok = main_tok_file.read_text(encoding="utf-8-sig").strip() if main_tok_file.is_file() else ""

    use_separate = bool(sep_tok and sep_tok != main_tok)
    mode = "separate_bot" if use_separate else "existing_bot"
    if use_separate:
        render_tpl(src_sk / "SKILL.md", openclaw_root / "workspace-video" / "skills" / "tao-video-reel" / "SKILL.md")
        if pro_sk.is_file():
            render_tpl(pro_sk, openclaw_root / "workspace-video" / "skills" / "xuong-video-ai-pro" / "SKILL.md")
            src_ex = pro_sk.parent / "examples"
            if src_ex.is_dir():
                vta_fs.copy_tree_resilient(src_ex, openclaw_root / "workspace-video" / "skills" / "xuong-video-ai-pro" / "examples")
        render_tpl(src_sk / "AGENTS.md", openclaw_root / "workspace-video" / "AGENTS.md")
        render_tpl(src_sk / "IDENTITY.md", openclaw_root / "workspace-video" / "IDENTITY.md")

    if merged_owners:
        merge_openclaw_config(
            state_dir=openclaw_root,
            mode=mode,
            bot_token=sep_tok if use_separate else "",
            owner_ids=merged_owners,
            api_key="",
            group_ids=merged_groups,
        )

    tg_meta_file.parent.mkdir(parents=True, exist_ok=True)
    tg_meta_file.write_text(
        json.dumps(
            {
                "mode": mode,
                "owner_ids": merged_owners,
                "group_ids": merged_groups,
                "standalone": False,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    vta_fs.rmtree_resilient(sa_vf)
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--openclaw-root", type=Path, required=True)
    args = parser.parse_args()
    adopted = adopt(args.openclaw_root.expanduser().resolve())
    if adopted:
        print(f"ADOPTED_STANDALONE_VIDEO_FACTORY: {args.openclaw_root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
