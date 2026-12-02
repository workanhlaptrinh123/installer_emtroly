"""Register the Zalo skill policy in an OpenClaw workspace."""

import json
import os
from pathlib import Path
import tempfile


def persist(workspace: Path) -> None:
    catalog = Path(__file__).with_name("github-skills.json")
    skills = json.loads(catalog.read_text(encoding="utf-8"))
    for skill in skills:
        if not (workspace / "skills" / skill["id"] / "SKILL.md").is_file():
            raise ValueError("Missing required Zalo skill: " + skill["id"])

    start = "<!-- emtroly-zalo-skills:start -->"
    end = "<!-- emtroly-zalo-skills:end -->"
    block = "\n".join([
        start,
        "## Required Zalo Personal skills",
        "",
        "For a Zalo Personal DM or group task, read and apply "
        "`skills/zalo-reliable-task-delivery/SKILL.md` before replying or using tools.",
        "Follow the installed workspace attachment policy when staging files and verify "
        "the platform receipt for the original destination.",
        "For a missing typing indicator, read `skills/openclaw-zalouser-typing-fix/SKILL.md` "
        "and check the active plugin. Obtain owner confirmation before restarting the Gateway.",
        "For session rotation on a Linux Docker host, read "
        "`skills/openclaw-zalo-context-rotation-70k/SKILL.md` and use the configured member threshold.",
        "",
        *[f"- [{skill['id']}]({skill['source']}) (commit `{skill['commit']}`)"
          for skill in skills],
        end,
    ])
    path = workspace / "AGENTS.md"
    if path.is_symlink():
        raise ValueError("Refusing redirected workspace policy")
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    before, marker, rest = existing.partition(start)
    if existing.count(start) != existing.count(end) or existing.count(start) > 1:
        raise ValueError("Invalid managed Zalo policy markers in AGENTS.md")
    if marker:
        _, separator, after = rest.partition(end)
        if not separator:
            raise ValueError("Invalid managed Zalo policy markers in AGENTS.md")
        content = before + block + after
    else:
        content = (existing.rstrip() + "\n\n" if existing.strip() else "") + block + "\n"
    if content == existing:
        return
    with tempfile.NamedTemporaryFile(mode="w", dir=workspace, encoding="utf-8",
                                     delete=False) as temporary:
        temporary.write(content)
    try:
        os.replace(temporary.name, path)
    finally:
        Path(temporary.name).unlink(missing_ok=True)


if __name__ == "__main__":
    import sys

    persist(Path(sys.argv[1]))
