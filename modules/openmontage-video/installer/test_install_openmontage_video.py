"""Unit tests for OpenMontageInc Video installer and App Store catalog integration."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[3]
INSTALLER_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(INSTALLER_DIR))

import install_openmontage_video as om_installer  # noqa: E402


class OpenMontageVideoModuleTests(unittest.TestCase):
    def test_catalog_lock_and_skill_entries_are_valid(self):
        catalog = json.loads((ROOT / "profiles/apps-catalog.json").read_text(encoding="utf-8"))
        matches = [a for a in catalog["apps"] if a.get("id") == "openmontage-video"]
        self.assertEqual(len(matches), 1)
        app = matches[0]
        self.assertEqual(app["name"], "OpenMontageInc Video")
        self.assertEqual(app["category"], "media")
        self.assertEqual(app["action_type"], "script")
        self.assertEqual(app["update_source_repo"], "https://github.com/OpenMontageInc/OpenMontage")
        self.assertEqual(len(app["api_keys"]), 6)
        self.assertEqual(len(app["base_urls"]), 6)

        lock = om_installer.read_lock()
        self.assertEqual(lock["product"], "openmontage-video")
        self.assertEqual(lock["source_repo"], "https://github.com/OpenMontageInc/OpenMontage")

        registry = json.loads((ROOT / "modules/registry.json").read_text(encoding="utf-8"))
        self.assertIn("openmontage-video", registry["optional_modules"])

        skill_map = json.loads((ROOT / "native/module-skills.json").read_text(encoding="utf-8"))
        self.assertEqual(skill_map.get("openmontage-video"), ["openmontage-video"])
        self.assertTrue((ROOT / "native/skills/openmontage-video/SKILL.md").is_file())
        self.assertTrue((ROOT / "modules/openmontage-video/skills/openmontage-video/SKILL.md").is_file())

    def test_zip_staging_preserves_env_strips_top_dir_and_handles_deep_paths(self):
        with tempfile.TemporaryDirectory(prefix="om-test-") as td:
            tmp = Path(td)
            fake_zip = tmp / "OpenMontage-mock.zip"
            deep_rel = (
                "OpenMontage-ba0f204eabf9e9e7ecbc7ad2f14a0c4988e39745/"
                ".agents/skills/music-to-video/references/templates/"
                "held-text-strobe-burst/assets/texture-mask-text/masks/sample.txt"
            )
            with zipfile.ZipFile(fake_zip, "w") as zf:
                zf.writestr("OpenMontage-ba0f204eabf9e9e7ecbc7ad2f14a0c4988e39745/render_demo.py", "print('ok')\n")
                zf.writestr("OpenMontage-ba0f204eabf9e9e7ecbc7ad2f14a0c4988e39745/.env", "SHOULD_NOT_OVERWRITE=1\n")
                zf.writestr(deep_rel, "deep-ok\n")

            local_appdata = tmp / "LocalAppData"
            oc_home = tmp / "openclaw"
            (oc_home / "workspace").mkdir(parents=True)
            (oc_home / "openclaw.json").write_text("{}", encoding="utf-8")

            target = local_appdata / "EmTroLy" / "Apps" / "openmontage-video"
            target.mkdir(parents=True)
            (target / ".env").write_text("OPENAI_API_KEY=keep-user-secret\n", encoding="utf-8")

            old_env = os.environ.copy()
            try:
                os.environ["LOCALAPPDATA"] = str(local_appdata)
                os.environ["OPENMONTAGE_SOURCE_DIR"] = str(fake_zip)
                os.environ["OPENMONTAGE_SKIP_DEPENDENCIES"] = "1"
                os.environ["OPENCLAW_CONFIG_PATH"] = str(oc_home / "openclaw.json")
                sys.argv = ["install_openmontage_video.py", "--no-open", "--reinstall"]
                rc = om_installer.main()
                self.assertEqual(rc, 0)
            finally:
                os.environ.clear()
                os.environ.update(old_env)

            self.assertTrue((target / "render_demo.py").is_file())
            self.assertEqual((target / ".env").read_text(encoding="utf-8"), "OPENAI_API_KEY=keep-user-secret\n")
            self.assertTrue((target / "openmontage-video.runtime.json").is_file())
            self.assertTrue((oc_home / "workspace/skills/openmontage-video/SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
