import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


RELEASE = Path(__file__).resolve().parents[1]
SKILLS = RELEASE / "native/skills"
REQUESTED = {
    "telegram-basic": {
        "cap-full-quyen-telegram-openclaw",
        "cap-quyen-telegram-admin-openclaw",
        "unify-openclaw-bot-workspace",
        "set-openclaw-agent-full-exec",
    },
    "zalo-personal": {
        "openclaw-zalo-reply-mention",
        "openclaw-telegram-zalo-qr-delivery",
        "telegram-zalo-owner-login",
    },
}


ZALO_CATALOG_SKILLS = {
    "openclaw-zalo-context-rotation-70k",
    "openclaw-zalouser-typing-fix",
    "zalo-reliable-task-delivery",
}
REQUESTED["zalo-personal"].update(ZALO_CATALOG_SKILLS)
REQUESTED["zalo-qr-basic"] = ZALO_CATALOG_SKILLS


class ReleaseSkillCatalogTests(unittest.TestCase):
    def test_requested_skills_and_dependencies_are_mapped(self):
        mapping = json.loads((RELEASE / "native/module-skills.json").read_text(encoding="utf-8"))
        for module, required in REQUESTED.items():
            self.assertTrue(required.issubset(mapping[module]))
            for skill in mapping[module]:
                self.assertTrue((SKILLS / skill / "SKILL.md").is_file(), skill)

    def test_pinned_github_sources_and_docker_workspace_policy(self):
        catalog = json.loads((SKILLS / "core-openclaw-zalo/github-skills.json").read_text(encoding="utf-8"))
        self.assertEqual({skill["id"] for skill in catalog}, ZALO_CATALOG_SKILLS)
        for skill in catalog:
            self.assertRegex(skill["commit"], r"^[a-f0-9]{40}$")
            self.assertEqual(skill["source"], f"https://github.com/nhuanlaptrinh/skills/tree/main/{skill['id']}")
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            workspace = state / "workspace"
            workspace.mkdir()
            agents = workspace / "AGENTS.md"
            agents.write_text("Existing member notes.\n", encoding="utf-8")
            command = [sys.executable, str(RELEASE / "docker/stage-zalo-text-guard.py"),
                       "--release", str(RELEASE), "--state", str(state), "--onboard"]
            for _ in range(2):
                subprocess.run(command, check=True, capture_output=True, text=True)
            policy = agents.read_text(encoding="utf-8")
            self.assertIn("Existing member notes.", policy)
            self.assertEqual(policy.count("<!-- emtroly-zalo-skills:start -->"), 1)
            for skill in catalog:
                self.assertIn(skill["source"], policy)
                self.assertTrue((workspace / "skills" / skill["id"] / "SKILL.md").is_file())

    def test_requested_module_payloads_match_native_sources(self):
        for module, skill in (
            ("telegram-basic", "cap-full-quyen-telegram-openclaw"),
            ("zalo-personal", "openclaw-zalo-reply-mention"),
            ("zalo-personal", "openclaw-telegram-zalo-qr-delivery"),
        ):
            native = SKILLS / skill
            payload = RELEASE / "modules" / module / "skills" / skill
            for source in native.rglob("*"):
                if source.is_file() and "__pycache__" not in source.parts and ".bak-" not in source.name and source.suffix != ".pyc":
                    self.assertEqual(source.read_bytes(), (payload / source.relative_to(native)).read_bytes(), str(source))

    def test_native_default_profile_installs_requested_skills(self):
        with tempfile.TemporaryDirectory() as directory:
            temporary = Path(directory)
            catalog = temporary / "catalog"
            catalog.mkdir()
            try:
                (catalog / "modules").symlink_to(RELEASE / "modules", target_is_directory=True)
                (catalog / "profiles").symlink_to(RELEASE / "profiles", target_is_directory=True)
                (catalog / "module-skills.json").symlink_to(RELEASE / "native/module-skills.json")
            except OSError as err:
                if getattr(err, "winerror", None) != 1314:
                    raise
                shutil.copytree(RELEASE / "modules", catalog / "modules")
                shutil.copytree(RELEASE / "profiles", catalog / "profiles")
                shutil.copy2(RELEASE / "native/module-skills.json", catalog / "module-skills.json")
            for profile, requested in (
                ("basic-assistant-full", ("telegram-basic", "zalo-personal")),
                ("installer-basic", ("zalo-qr-basic",)),
            ):
                root = temporary / profile
                subprocess.run(
                    [sys.executable, "-B", str(RELEASE / "native/module-manager.py"), "install",
                     "--openclaw-root", str(root), "--catalog-root", str(catalog),
                     "--skills-source", str(SKILLS), "--profile", profile],
                    check=True, capture_output=True, text=True,
                )
                self.assertIn("skills/zalo-reliable-task-delivery/SKILL.md",
                              (root / "workspace/AGENTS.md").read_text(encoding="utf-8"))
                for module in requested:
                    installed = json.loads((root / "module-state" / f"{module}.json").read_text(encoding="utf-8"))
                    self.assertTrue(REQUESTED[module].issubset(installed["skills"]))
                    for skill in REQUESTED[module]:
                        self.assertTrue((root / "workspace/skills" / skill / "SKILL.md").is_file())



if __name__ == "__main__":
    unittest.main()
