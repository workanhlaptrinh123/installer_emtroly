#!/usr/bin/env python3
"""Unit and clean-room verification tests for mandatory Ditto lip-sync installation in MC Video."""

from __future__ import annotations

import json
import os
from pathlib import Path
import pickle
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
MODULE_ROOT = HERE.parent
OVERLAY_RAW_EDITOR = MODULE_ROOT / "overlays" / "raw-editor"
REPO_ROOT = MODULE_ROOT.parents[1]

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(OVERLAY_RAW_EDITOR))

import install_mc_video  # noqa: E402
import install_ditto_runtime  # noqa: E402


class McVideoDittoInstallerTests(unittest.TestCase):
    def test_apps_catalog_detect_path_requires_ditto_ready_marker(self) -> None:
        catalog = json.loads((REPO_ROOT / "profiles" / "apps-catalog.json").read_text(encoding="utf-8"))
        mc = next(app for app in catalog["apps"] if app.get("id") == "mc-video")
        self.assertTrue(mc["detect_path"].endswith("mc-video\\ditto-ready.json"))
        self.assertTrue(mc["unix_detect_path"].endswith("mc-video/ditto-ready.json"))

    def test_ditto_bundle_pack_contains_patched_source_and_cpu_config(self) -> None:
        bundle = OVERLAY_RAW_EDITOR / "ditto_bundle.pack"
        self.assertTrue(bundle.is_file(), "ditto_bundle.pack must exist in overlays/raw-editor")
        self.assertGreater(bundle.stat().st_size, 50_000)

        with tempfile.TemporaryDirectory(prefix="ditto-unicode-Nguyễn-") as tmp:
            rt = Path(tmp) / "presenter-runtime"
            ditto_dir = install_ditto_runtime.ensure_ditto_source(rt, OVERLAY_RAW_EDITOR)
            self.assertTrue((ditto_dir / "inference.py").is_file())
            self.assertTrue((ditto_dir / "stream_pipeline_offline.py").is_file())

            # Verify compiler-free blend fallback (no pyximport at module import time)
            blend_txt = (ditto_dir / "core" / "utils" / "blend" / "__init__.py").read_text(encoding="utf-8")
            self.assertNotIn("pyximport.install()", blend_txt)
            self.assertIn("def blend_images_cy", blend_txt)

            # Verify Unicode-safe MediaPipe buffer loading
            lmk_txt = (ditto_dir / "core" / "aux_models" / "modules" / "landmark478.py").read_text(encoding="utf-8")
            self.assertIn("model_asset_buffer", lmk_txt)

            # Verify CPU-default, 10-step config pkl (works even on bare CI Python without numpy)
            cfg_pkl = ditto_dir / "checkpoints" / "ditto_cfg" / "v0.4_hubert_cfg_pytorch.pkl"
            self.assertTrue(cfg_pkl.is_file())
            raw_pkl = cfg_pkl.read_bytes()
            self.assertGreater(len(raw_pkl), 20_000)
            self.assertNotIn(b"\x04cuda", raw_pkl)
            self.assertIn(b"\x03cpu", raw_pkl)

    def test_install_dependencies_invokes_mandatory_ditto_installer(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mc-dep-test-") as tmp:
            raw_editor = Path(tmp) / "raw-editor"
            raw_editor.mkdir(parents=True)
            venv_py = raw_editor / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            venv_py.parent.mkdir(parents=True, exist_ok=True)
            venv_py.write_bytes(b"stub")
            (raw_editor / "install_ditto_runtime.py").write_text("print('ok')\n", encoding="utf-8")
            (raw_editor / "node_modules" / "hyperframes" / "dist").mkdir(parents=True, exist_ok=True)
            (raw_editor / "node_modules" / "hyperframes" / "dist" / "cli.js").write_text("// stub\n", encoding="utf-8")

            recorded_streaming: list[list[str]] = []

            def fake_streaming(cmd: list[str], cwd: Path | None = None, timeout: int = 3600) -> str:
                recorded_streaming.append(cmd)
                return "[Ditto] OK"

            env_patch = {
                "MC_VIDEO_SKIP_DEPENDENCIES": "0",
                "MC_VIDEO_SKIP_DITTO": "0",
                "MC_VIDEO_SKIP_BROWSER_ENSURE": "1",
                "MC_VIDEO_SKIP_MODEL_PREWARM": "1",
            }
            with (
                mock.patch.dict(os.environ, env_patch, clear=False),
                mock.patch.object(install_mc_video, "_ensure_host_media_prereqs"),
                mock.patch.object(install_mc_video, "run"),
                mock.patch.object(install_mc_video, "run_streaming", side_effect=fake_streaming),
            ):
                install_mc_video.install_dependencies(raw_editor)

            self.assertEqual(len(recorded_streaming), 1)
            self.assertIn("install_ditto_runtime.py", " ".join(recorded_streaming[0]))

    def test_codex_cli_self_heal_redacts_secrets_and_retries(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ditto-heal-") as tmp:
            rt = Path(tmp) / "rt"
            editor = Path(tmp) / "raw-editor"
            rt.mkdir()
            editor.mkdir()
            fake_codex = Path(tmp) / ("codex.cmd" if os.name == "nt" else "codex")
            fake_codex.write_text("@echo off\r\nexit /b 0\r\n" if os.name == "nt" else "#!/bin/sh\nexit 0\n", encoding="utf-8")
            if os.name != "nt":
                fake_codex.chmod(0o755)

            captured_args: list[list[str]] = []

            def fake_run(cmd, **kwargs):
                captured_args.append(list(cmd))
                return subprocess.CompletedProcess(cmd, 0, stdout="fixed", stderr="")

            secret = "sk-secretKey1234567890ABCDEF"
            with (
                mock.patch.object(install_ditto_runtime, "_discover_codex_cli", return_value=str(fake_codex)),
                mock.patch.object(install_ditto_runtime, "_discover_codex_api_key", return_value=secret),
                mock.patch.object(install_ditto_runtime.subprocess, "run", side_effect=fake_run),
            ):
                ok = install_ditto_runtime._attempt_codex_self_heal(
                    rt, editor, f"Failed pip with token {secret} and 123456789:AAHabcdefghijklmnopqrstuvwxYZ1234"
                )

            self.assertTrue(ok)
            self.assertEqual(len(captured_args), 1)
            joined = " ".join(captured_args[0])
            self.assertNotIn(secret, joined)
            self.assertIn("***REDACTED***", joined)
            self.assertIn("***TG_TOKEN***", joined)


if __name__ == "__main__":
    unittest.main()
