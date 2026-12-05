# -*- coding: utf-8 -*-
"""Tests for installing and adopting Video Factory when Em Trợ Lý (OpenClaw) is not installed yet."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

INSTALLER_DIR = Path(__file__).resolve().parents[1] / "installer"
if str(INSTALLER_DIR) not in sys.path:
    sys.path.insert(0, str(INSTALLER_DIR))

from adopt_standalone import adopt  # noqa: E402
from install_engine import InstallOptions, _venv_python_path, run_install  # noqa: E402
from openclaw_detect import detect_openclaw, standalone_state_dir  # noqa: E402


class StandaloneVideoFactoryInstallTests(unittest.TestCase):
    def test_detect_and_install_standalone_then_adopt_into_openclaw(self):
        with tempfile.TemporaryDirectory(prefix="vf-standalone-test-") as td:
            base = Path(td)
            home = base / "home"
            local_app = base / "localapp"
            sa_override = local_app / "EmTroLy" / "Apps" / "video-factory-ai"
            home.mkdir(parents=True)
            local_app.mkdir(parents=True)

            clean_path = os.pathsep.join(
                p for p in os.environ.get("PATH", "").split(os.pathsep) if "openclaw" not in p.lower()
            )
            env_patch = {
                "USERPROFILE": str(home),
                "HOME": str(home),
                "LOCALAPPDATA": str(local_app),
                "PATH": clean_path,
                "EMTROLY_VIDEO_STANDALONE_DIR": str(sa_override),
                "OPENCLAW_STATE_DIR": "",
                "OPENCLAW_CONFIG_PATH": "",
                "VIDEO_FACTORY_SKIP_BROWSER_ENSURE": "1",
                "VIDEO_FACTORY_SKIP_MODEL_PREWARM": "1",
                "VIDEO_FACTORY_SKIP_WORKER_START": "1",
                "VIDEO_FACTORY_SKIP_USER_ENV_WRITE": "1",
                "VIDEO_FACTORY_SKIP_OPENCLAW_BOOTSTRAP": "1",
            }
            with mock.patch.dict(os.environ, env_patch, clear=False):
                # 1. Before Em Trợ Lý is installed, detect_openclaw resolves standalone state dir cleanly
                detected = detect_openclaw()
                self.assertFalse(detected.found)
                self.assertEqual(Path(detected.state_dir), standalone_state_dir())
                self.assertFalse((home / "openclaw").exists())

                # Pre-create dummy venv python so update_only exercises full standalone file + config setup fast
                vf_dir = Path(detected.state_dir) / "video-factory"
                fake_venv_py = _venv_python_path(vf_dir)
                fake_venv_py.parent.mkdir(parents=True, exist_ok=True)
                fake_venv_py.write_bytes(b"")
                # Also pre-populate hyperframes package.json matching desired version to skip npm network call
                src_pkg = json.loads((INSTALLER_DIR.parent / "video_factory" / "package.json").read_text(encoding="utf-8"))
                hf_ver = str(src_pkg["dependencies"]["hyperframes"]).lstrip("^~")
                hf_pkg = vf_dir / "node_modules" / "hyperframes" / "package.json"
                hf_pkg.parent.mkdir(parents=True, exist_ok=True)
                hf_pkg.write_text(json.dumps({"name": "hyperframes", "version": hf_ver}), encoding="utf-8")

                steps_log = []
                logs = []
                opts = InstallOptions(
                    env=detected,
                    mode="existing_bot",
                    bot_token="",
                    owner_ids=["6980864856"],
                    group_ids=["-100987654321"],
                    api_key="sk-test-standalone-key",
                    enable_codex_heal=False,
                    install_video_core=True,
                    update_only=True,
                )
                with mock.patch("install_engine._find_python312", return_value=sys.executable), mock.patch(
                    "install_engine._run"
                ) as mock_run:
                    mock_run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
                    ok = run_install(opts, lambda i, s, m: steps_log.append((i, s, m)), logs.append)

                self.assertTrue(ok, "\n".join(logs))
                self.assertFalse((home / "openclaw").exists(), "Standalone install must not create ~/openclaw prematurely")
                self.assertTrue((vf_dir / "make_reel.py").is_file())
                self.assertTrue((vf_dir / "worker.py").is_file())
                self.assertTrue((vf_dir / ".env").is_file())
                self.assertIn("TOKEN_CODEX_API_KEY=sk-test-standalone-key", (vf_dir / ".env").read_text(encoding="utf-8"))

                tg_meta = json.loads((vf_dir / "config" / "telegram.json").read_text(encoding="utf-8"))
                self.assertTrue(tg_meta["standalone"])
                self.assertEqual(tg_meta["owner_ids"], ["6980864856"])
                self.assertEqual(tg_meta["group_ids"], ["-100987654321"])

                # Re-detect picks up saved standalone owner_ids and api_key
                re_detected = detect_openclaw()
                self.assertFalse(re_detected.found)
                self.assertEqual(re_detected.existing_owners, ["6980864856"])
                self.assertEqual(re_detected.existing_api_key, "sk-test-standalone-key")

                # 2. Simulate Em Trợ Lý installed afterwards at ~/openclaw and run adopt()
                oc_root = home / "openclaw"
                (oc_root / "workspace" / "skills").mkdir(parents=True)
                (oc_root / "openclaw.json").write_text(
                    json.dumps(
                        {
                            "agents": {"entries": {"main": {"name": "Em Trợ Lý"}}},
                            "channels": {"telegram": {"defaultAccount": "emtroly", "accounts": {"emtroly": {"allowFrom": ["6980864856"]}}}},
                            "commands": {"ownerAllowFrom": ["telegram:6980864856"]},
                        }
                    ),
                    encoding="utf-8",
                )
                with mock.patch("adopt_standalone.subprocess.run") as mock_adopt_run:
                    mock_adopt_run.return_value = mock.Mock(returncode=0)
                    adopted = adopt(oc_root)

                self.assertTrue(adopted)
                self.assertTrue((oc_root / "video-factory" / "make_reel.py").is_file())
                self.assertTrue((oc_root / "workspace" / "skills" / "tao-video-reel" / "SKILL.md").is_file())
                skill_txt = (oc_root / "workspace" / "skills" / "tao-video-reel" / "SKILL.md").read_text(encoding="utf-8")
                self.assertIn(str(oc_root / "video-factory"), skill_txt)

                adopted_meta = json.loads((oc_root / "video-factory" / "config" / "telegram.json").read_text(encoding="utf-8"))
                self.assertFalse(adopted_meta["standalone"])
                self.assertIn("6980864856", adopted_meta["owner_ids"])

                merged_oc = json.loads((oc_root / "openclaw.json").read_text(encoding="utf-8"))
                self.assertGreaterEqual(merged_oc["channels"]["telegram"]["mediaMaxMb"], 50)
                acc_groups = merged_oc["channels"]["telegram"]["accounts"]["emtroly"]["groups"]
                self.assertIn("-100987654321", acc_groups)
                self.assertIs(acc_groups["-100987654321"]["requireMention"], False)


if __name__ == "__main__":
    unittest.main()
