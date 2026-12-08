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

    def test_gateway_fails_over_when_stale_os_env_key_returns_http_401(self) -> None:
        import io
        from urllib.error import HTTPError

        # Load generate_video with lightweight stubs for editor-only sibling modules not stored in overlays
        stub_names = ("commands", "illustration", "pexels", "renderer", "social_video", "cache", "voice_ai_tts", "typography")
        saved_mods = {k: sys.modules.get(k) for k in (*stub_names, "generate_voice", "multi_cutaway", "generate_video")}
        try:
            import types

            typo_mod = types.ModuleType("typography")
            typo_mod.FONT_CSS = Path("be-vietnam-pro.css")
            typo_mod.FONT_FILE = Path("be-vietnam-pro.woff2")
            sys.modules["typography"] = typo_mod

            cmd_mod = types.ModuleType("commands")
            cmd_mod.plain = lambda s: str(s or "").lower()
            sys.modules["commands"] = cmd_mod

            ill_mod = types.ModuleType("illustration")
            ill_mod.add_illustration = lambda *a, **kw: {}
            sys.modules["illustration"] = ill_mod

            pex_mod = types.ModuleType("pexels")
            pex_mod.download_cutaway = lambda *a, **kw: None
            sys.modules["pexels"] = pex_mod

            ren_mod = types.ModuleType("renderer")
            ren_mod.render = lambda *a, **kw: None
            sys.modules["renderer"] = ren_mod

            soc_mod = types.ModuleType("social_video")
            sys.modules["social_video"] = soc_mod

            cache_mod = types.ModuleType("cache")
            sys.modules["cache"] = cache_mod

            tts_mod = types.ModuleType("voice_ai_tts")

            def _load_env(path: Path) -> dict[str, str]:
                out: dict[str, str] = {}
                if Path(path).is_file():
                    for ln in Path(path).read_text(encoding="utf-8").splitlines():
                        if "=" in ln and not ln.strip().startswith("#"):
                            k, v = ln.split("=", 1)
                            out[k.strip()] = v.strip()
                return out

            tts_mod.load_env = _load_env
            tts_mod.env_value = lambda d, k, default="": d.get(k) or os.environ.get(k, default)
            sys.modules["voice_ai_tts"] = tts_mod

            gv_voice = types.ModuleType("generate_voice")
            gv_voice.tts = tts_mod
            gv_voice.presenter_runtime = lambda: Path(tempfile.gettempdir())
            sys.modules["generate_voice"] = gv_voice

            sys.modules.pop("generate_video", None)
            import importlib
            gv = importlib.import_module("generate_video")

            with tempfile.TemporaryDirectory(prefix="mc-401-failover-") as tmp:
                fake_home = Path(tmp) / "home"
                fake_editor = Path(tmp) / "raw-editor"
                (fake_home / "openclaw").mkdir(parents=True)
                fake_editor.mkdir(parents=True)

                (fake_editor / ".env").write_text(
                    'PBAI_CODEX_API_KEY="Bearer sk-valid-active-key-999"\n'
                    "PBAI_CODEX_BASE_URL=https://codex.anhlaptrinh.vn/v1\n",
                    encoding="utf-8",
                )
                (fake_home / "openclaw" / "member-provider.secret").write_text(
                    "sk-backup-member-secret-888\n",
                    encoding="utf-8",
                )

                seen_auth_headers: list[str] = []

                class _FakeResp:
                    def __init__(self, body_bytes: bytes):
                        self._buf = io.BytesIO(body_bytes)

                    def __enter__(self):
                        return self

                    def __exit__(self, *exc):
                        return False

                    def read(self, n: int = -1) -> bytes:
                        return self._buf.read(n)

                class _FakeOpener:
                    def open(self, req, timeout=300):
                        auth = req.get_header("Authorization") or ""
                        seen_auth_headers.append(auth)
                        if auth == "Bearer sk-stale-revoked-hkcu-000":
                            raise HTTPError(
                                req.full_url,
                                401,
                                "Unauthorized",
                                hdrs=None,
                                fp=io.BytesIO(b'{"error":"API key required for remote API access"}'),
                            )
                        if auth == "Bearer sk-valid-active-key-999":
                            return _FakeResp(b'{"choices":[{"message":{"content":"{\\"ok\\":true}"}}]}')
                        raise AssertionError(f"Unexpected Authorization header: {auth}")

                gv._WORKING_CODEX_KEY = ""
                with (
                    mock.patch.object(gv.edit, "HERE", fake_editor),
                    mock.patch.object(gv.Path, "home", return_value=fake_home),
                    mock.patch.dict(
                        os.environ,
                        {"TOKEN_CODEX_API_KEY": "sk-stale-revoked-hkcu-000", "LOCALAPPDATA": str(Path(tmp) / "local")},
                        clear=True,
                    ),
                    mock.patch.object(gv, "build_opener", return_value=_FakeOpener()),
                ):
                    initial_key = gv.configured_key()
                    self.assertEqual(initial_key, "sk-stale-revoked-hkcu-000")

                    res1 = gv.gateway(initial_key, "chat/completions", {"model": "gpt-6.2-astra"}, "kịch bản", 65536)
                    self.assertIn("choices", res1)
                    self.assertEqual(
                        seen_auth_headers,
                        ["Bearer sk-stale-revoked-hkcu-000", "Bearer sk-valid-active-key-999"],
                    )
                    # Subsequent calls must immediately use the cached verified working key without hitting 401 again!
                    self.assertEqual(gv.configured_key(), "sk-valid-active-key-999")
                    seen_auth_headers.clear()
                    res2 = gv.gateway(gv.configured_key(), "chat/completions", {"model": "gpt-6.2-astra"}, "kịch bản", 65536)
                    self.assertIn("choices", res2)
                    self.assertEqual(seen_auth_headers, ["Bearer sk-valid-active-key-999"])
        finally:
            for k, orig in saved_mods.items():
                if orig is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = orig

    def test_sync_raw_editor_env_seeds_and_repairs_placeholder_keys(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mc-env-sync-") as tmp:
            target = Path(tmp) / "mc-video"
            raw_editor = target / "raw-editor"
            raw_editor.mkdir(parents=True)
            oc_dir = Path(tmp) / "openclaw"
            oc_dir.mkdir()
            oc_cfg = oc_dir / "openclaw.json"
            oc_cfg.write_text("{}\n", encoding="utf-8")
            (oc_dir / "member-provider.secret").write_text("sk-fresh-openclaw-key-777\n", encoding="utf-8")

            # 1. Seeds missing .env
            install_mc_video.sync_raw_editor_env(target, oc_cfg)
            env_txt = (raw_editor / ".env").read_text(encoding="utf-8")
            self.assertIn("PBAI_CODEX_API_KEY=sk-fresh-openclaw-key-777", env_txt)

            # 2. Repairs placeholder key
            (raw_editor / ".env").write_text("PBAI_CODEX_API_KEY=sk-your-key-here\nCUSTOM_FLAG=1\n", encoding="utf-8")
            install_mc_video.sync_raw_editor_env(target, oc_cfg)
            env_txt2 = (raw_editor / ".env").read_text(encoding="utf-8")
            self.assertIn("PBAI_CODEX_API_KEY=sk-fresh-openclaw-key-777", env_txt2)
            self.assertIn("CUSTOM_FLAG=1", env_txt2)

            # 3. Preserves custom non-placeholder key unless explicit_api_key is passed
            (raw_editor / ".env").write_text("PBAI_CODEX_API_KEY=sk-custom-user-override\n", encoding="utf-8")
            install_mc_video.sync_raw_editor_env(target, oc_cfg)
            self.assertIn("PBAI_CODEX_API_KEY=sk-custom-user-override", (raw_editor / ".env").read_text(encoding="utf-8"))
            install_mc_video.sync_raw_editor_env(target, oc_cfg, explicit_api_key="sk-rotated-explicit-999")
            self.assertIn("PBAI_CODEX_API_KEY=sk-rotated-explicit-999", (raw_editor / ".env").read_text(encoding="utf-8"))

    def test_self_recorded_video_preserves_natural_brightness_without_dark_scrims(self) -> None:
        import importlib
        import types

        css_path = OVERLAY_RAW_EDITOR / "templates" / "social-talking-head.css"
        self.assertTrue(css_path.is_file())
        css_txt = css_path.read_text(encoding="utf-8")
        self.assertIn('.social[data-natural-video="1"] .scrim-top', css_txt)
        self.assertIn('.social[data-natural-video="1"] .scrim-bottom', css_txt)

        pipeline_txt = (OVERLAY_RAW_EDITOR / "pipeline.py").read_text(encoding="utf-8")
        self.assertNotIn("eq=contrast=1.04", pipeline_txt)
        self.assertIn('"naturalVideoBrightness": True', pipeline_txt)

        stub_names = ("social_video", "typography", "renderer", "pipeline")
        saved = {name: sys.modules.get(name) for name in stub_names}
        try:
            sv_mod = types.ModuleType("social_video")
            sv_mod.STYLE = "social-talking-head"
            sv_mod.TEMPLATE = {"sound": {"minGap": 1.2, "maxHits": 4, "volume": 0.2}}
            sv_mod.visual_plan = lambda _b="", visual=None: {
                "id": "technology",
                "accent": "#7DE7FF",
                "ink": "#102532",
                "paper": "#F0FBFF",
                "bg": "#101C2B",
                "caption": "pill",
                "transition": "fade",
                "motion": "rise",
                **(visual or {}),
            }
            sys.modules["social_video"] = sv_mod

            typo_mod = types.ModuleType("typography")
            typo_mod.FONT_CSS = Path("be-vietnam-pro.css")
            typo_mod.FONT_FILE = Path("BeVietnamPro.woff2")
            typo_mod.ILLUSTRATION_FILE = "illustration.svg"
            typo_mod.embed_illustration_font = lambda b: b
            sys.modules["typography"] = typo_mod

            sys.modules.pop("pipeline", None)
            sys.modules.pop("renderer", None)
            ren = importlib.import_module("renderer")

            base_project = {
                "style": "social-talking-head",
                "theme": {"id": "technology"},
                "source": {"duration": 6.0},
                "segments": [{"start": 0.0, "end": 6.0, "keep": True, "reason": ""}],
                "assets": [],
                "zooms": [],
                "brolls": [],
                "graphics": [],
                "titles": [{"start": 0.0, "end": 2.4, "text": "Mở đầu thực tế"}],
                "captions": [{"start": 0.2, "end": 3.0, "text": "Video tự quay sáng rõ tự nhiên"}],
            }
            spans, frames = ren.edit_map(base_project)

            # 1) Self-recorded real video: MUST NOT include dark scrim-top / scrim-bottom overlays
            real_proj = {**base_project, "naturalVideoBrightness": True}
            html_real = ren.composition(real_proj, spans, frames)
            self.assertIn('data-natural-video="1"', html_real)
            self.assertNotIn('<div class="scrim-top"></div>', html_real)
            self.assertNotIn('<div class="scrim-bottom"></div>', html_real)

            # 2) Directory without Nguoi-Dan.png (raw self-recorded import) also defaults to preserving natural brightness
            with tempfile.TemporaryDirectory(prefix="mc-bright-check-") as td:
                proj_dir = Path(td)
                self.assertTrue(ren._should_preserve_natural_brightness(base_project, proj_dir))
                (proj_dir / "Nguoi-Dan.png").write_bytes(b"png")
                self.assertFalse(ren._should_preserve_natural_brightness(base_project, proj_dir))

            # 3) Pure synthetic AI presenter without user video keeps standard studio scrims
            synth_proj = {**base_project, "naturalVideoBrightness": False}
            html_synth = ren.composition(synth_proj, spans, frames)
            self.assertNotIn('data-natural-video="1"', html_synth)
            self.assertIn('<div class="scrim-top"></div>', html_synth)
            self.assertIn('<div class="scrim-bottom"></div>', html_synth)
        finally:
            for name, orig in saved.items():
                if orig is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = orig

    def test_separate_bot_merge_survives_acl_locked_and_broken_legacy_skills(self) -> None:
        import stat

        with tempfile.TemporaryDirectory(prefix="mc-winerr5-repro-") as td:
            root = Path(td)
            oc_dir = root / ".openclaw"
            ws_skills = oc_dir / "workspace" / "skills"
            ws_skills.mkdir(parents=True)
            (oc_dir / "workspace" / "AGENTS.md").write_text("# Main Assistant Rules\n", encoding="utf-8")

            # 1) Valid skill containing a read-only file (must succeed on both 1st and 2nd sync)
            good_sk = ws_skills / "core-openclaw-telegram"
            good_sk.mkdir()
            good_md = good_sk / "SKILL.md"
            good_md.write_text("# Telegram Skill\n", encoding="utf-8")
            os.chmod(good_md, stat.S_IREAD)

            # 2) Ignored heavy runtime subfolder inside a valid skill must not be copied
            (good_sk / "node_modules" / "pkg").mkdir(parents=True)
            (good_sk / "node_modules" / "pkg" / "index.js").write_text("// heavy\n", encoding="utf-8")

            # 3) Broken junction / dangling symlink inside workspace/skills
            broken_target = root / "deleted-codex-sandbox-target"
            broken_target.mkdir()
            broken_link = ws_skills / "openai-docs"
            if os.name == "nt":
                subprocess.run(["cmd", "/c", "mklink", "/J", str(broken_link), str(broken_target)], check=True, capture_output=True)
            else:
                broken_link.symlink_to(broken_target, target_is_directory=True)
            broken_target.rmdir()

            # 4) Exact WinError 5 / Access is denied legacy skill folders
            locked_names = ("cap-quyen-telegram-admin-openclaw", "imagegen")
            locked_dirs: list[Path] = []
            for lname in locked_names:
                ldir = ws_skills / lname
                ldir.mkdir()
                (ldir / "SKILL.md").write_text("# Locked Skill\n", encoding="utf-8")
                locked_dirs.append(ldir)
                if os.name == "nt":
                    subprocess.run(
                        ["icacls", str(ldir), "/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)(F)"],
                        check=False,
                        capture_output=True,
                    )
                else:
                    os.chmod(ldir, 0)

            target_app = root / "mc-video-app"
            (target_app / "raw-editor").mkdir(parents=True)
            (target_app / "openclaw-video").mkdir(parents=True)
            oc_cfg = oc_dir / "openclaw.json"
            oc_cfg.write_text(
                json.dumps(
                    {
                        "commands": {"ownerAllowFrom": ["telegram:123456789"]},
                        "channels": {
                            "telegram": {
                                "enabled": True,
                                "defaultAccount": "emtroly",
                                "accounts": {
                                    "emtroly": {
                                        "enabled": True,
                                        "allowFrom": ["123456789"],
                                        "groups": {"-100987654321": {"requireMention": False}},
                                    }
                                },
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            lock = install_mc_video.read_lock()
            tg_opts = {
                "explicit": True,
                "mode": "separate_bot",
                "bot_token": "999888777:AAHseparateMcVideoBotToken123456789",
                "owner_ids": "",
                "group_ids": "",
                "api_key": "",
            }
            try:
                with mock.patch.dict(os.environ, {"MC_VIDEO_SKIP_DEPENDENCIES": "1"}, clear=False):
                    res1 = install_mc_video.merge_plugin_config(oc_cfg, target_app, lock, tg_opts=tg_opts)
                    # Second run verifies idempotent overwrite over read-only synced files
                    res2 = install_mc_video.merge_plugin_config(oc_cfg, target_app, lock, tg_opts=tg_opts)

                self.assertIsNotNone(res1)
                self.assertIsNotNone(res2)
                assert res1 is not None
                self.assertEqual(res1["mode"], "separate_bot")
                self.assertEqual(res1["account_id"], "trolymcvideo")

                ded_ws = oc_dir / "workspace-mc-video"
                self.assertTrue((ded_ws / "AGENTS.md").is_file())
                self.assertIn("emtroly-video-script-approval:start", (ded_ws / "AGENTS.md").read_text(encoding="utf-8"))
                self.assertTrue((ded_ws / "skills" / "mc-video" / "SKILL.md").is_file())
                self.assertTrue((ded_ws / "skills" / "core-openclaw-telegram" / "SKILL.md").is_file())
                self.assertFalse((ded_ws / "skills" / "core-openclaw-telegram" / "node_modules").exists())
                self.assertIn("openai-docs", res1["skipped_workspace_skills"])

                # If current OS user is non-root / UAC-filtered (so ACL lock actually denied access), verify locked skills were skipped cleanly
                probe_denied = False
                try:
                    list(os.scandir(locked_dirs[0]))
                except OSError:
                    probe_denied = True
                if probe_denied:
                    for lname in locked_names:
                        self.assertIn(lname, res1["skipped_workspace_skills"])
                        self.assertFalse((ded_ws / "skills" / lname).exists())

                merged_doc = json.loads(oc_cfg.read_text(encoding="utf-8"))
                self.assertIn("mc-video-creator", merged_doc["agents"]["entries"])
                self.assertIn("phongbanai-video", merged_doc["plugins"]["entries"])
            finally:
                try:
                    os.chmod(good_md, stat.S_IWRITE | stat.S_IREAD)
                except OSError:
                    pass
                for ldir in locked_dirs:
                    if os.name == "nt":
                        subprocess.run(["icacls", str(ldir), "/reset", "/T", "/C"], check=False, capture_output=True)
                    else:
                        try:
                            os.chmod(ldir, 0o755)
                        except OSError:
                            pass
                try:
                    if broken_link.is_symlink() or broken_link.exists():
                        if os.name == "nt":
                            subprocess.run(["cmd", "/c", "rmdir", str(broken_link)], check=False, capture_output=True)
                        else:
                            broken_link.unlink(missing_ok=True)
                except OSError:
                    pass


if __name__ == "__main__":
    unittest.main()
