"""Unit tests for OpenMontageInc Video installer, OpenClaw Telegram plugin, and studio renderer."""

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
STUDIO_DIR = Path(__file__).resolve().parents[1] / "studio"
sys.path.insert(0, str(INSTALLER_DIR))
sys.path.insert(0, str(STUDIO_DIR))

import install_openmontage_video as om_installer  # noqa: E402
import telegram_studio_render as om_studio  # noqa: E402


class OpenMontageVideoModuleTests(unittest.TestCase):
    def test_catalog_lock_plugin_and_skill_entries_are_valid(self):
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

        plugin_manifest = json.loads(
            (ROOT / "modules/openmontage-video/openclaw-plugin/openclaw.plugin.json").read_text(encoding="utf-8")
        )
        self.assertEqual(plugin_manifest["id"], "openmontage-video")
        self.assertEqual(plugin_manifest["commandAliases"][0]["name"], "openmontage")

        registry = json.loads((ROOT / "modules/registry.json").read_text(encoding="utf-8"))
        self.assertIn("openmontage-video", registry["optional_modules"])

        skill_map = json.loads((ROOT / "native/module-skills.json").read_text(encoding="utf-8"))
        self.assertEqual(skill_map.get("openmontage-video"), ["openmontage-video"])
        self.assertTrue((ROOT / "native/skills/openmontage-video/SKILL.md").is_file())
        self.assertTrue((ROOT / "modules/openmontage-video/skills/openmontage-video/SKILL.md").is_file())

    def test_piper_quang_huy_defaults_and_minimal_plan(self):
        self.assertEqual(om_studio.VOICE_ID, "piper-quang-huy")
        self.assertEqual(om_studio.PIPER_SPEAKER_ID, 2)
        spoken = om_studio.normalize_vi_pronunciation("Dùng OpenClaw và OpenMontage xuất MP4 Full HD")
        self.assertIn("Ô pần Clo", spoken)
        self.assertIn("Ô pần Mông ta", spoken)
        self.assertIn("em pi bốn", spoken)

        clean, dur, aspect = om_studio.parse_brief_options("/openmontage Tạo video 15s dọc về 3 mẹo tiết kiệm điện")
        self.assertEqual(dur, 15)
        self.assertEqual(aspect, "9:16")
        self.assertIn("tiết kiệm điện", clean)
        props, sections = om_studio.build_minimal_plan(clean, dur, aspect)
        self.assertEqual(len(sections), 4)
        self.assertEqual(len(props["steps"]), 3)

    def test_zip_staging_preserves_env_registers_plugin_and_handles_deep_paths(self):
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
            (oc_home / "openclaw.json").write_text(
                json.dumps({"channels": {"telegram": {"defaultAccount": "emtroly"}}}),
                encoding="utf-8",
            )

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
            self.assertTrue((target / "studio/telegram_studio_render.py").is_file())
            self.assertTrue((target / "openclaw-plugin/index.mjs").is_file())
            self.assertEqual((target / ".env").read_text(encoding="utf-8"), "OPENAI_API_KEY=keep-user-secret\n")
            self.assertTrue((oc_home / "workspace/skills/openmontage-video/SKILL.md").is_file())

            oc_cfg = json.loads((oc_home / "openclaw.json").read_text(encoding="utf-8"))
            self.assertTrue(oc_cfg["plugins"]["entries"]["openmontage-video"]["enabled"])
            self.assertNotIn("allowPromptInjection", oc_cfg["plugins"]["entries"]["openmontage-video"].get("hooks", {}))
            self.assertFalse(oc_cfg["plugins"]["entries"]["openmontage-video"]["hooks"]["allowPromptModification"])
            self.assertEqual(oc_cfg["plugins"]["entries"]["openmontage-video"]["config"]["accountId"], "emtroly")


if __name__ == "__main__":
    unittest.main()
