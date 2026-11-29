import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

VIDEO_FACTORY_DIR = Path(__file__).resolve().parents[1] / "video_factory"
if str(VIDEO_FACTORY_DIR) not in sys.path:
    sys.path.insert(0, str(VIDEO_FACTORY_DIR))

import fast_renderer
import make_reel


class MakeReelEnvTests(unittest.TestCase):
    def test_find_bin_discovers_member_installer_ffmpeg(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ff_bin = tmp_path / "MemberInstaller" / "dependencies" / "ffmpeg-9.0.2-essentials_build" / "bin"
            ff_bin.mkdir(parents=True)
            exe_name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
            expected = ff_bin / exe_name
            expected.write_bytes(b"")

            with mock.patch.object(make_reel.shutil, "which", return_value=None), mock.patch.dict(
                os.environ, {"LOCALAPPDATA": str(tmp_path)}
            ):
                if os.name == "nt":
                    self.assertEqual(make_reel.find_bin("ffmpeg"), str(expected))
                else:
                    with mock.patch.object(
                        make_reel, "_candidate_bin_dirs", return_value=[ff_bin]
                    ):
                        self.assertEqual(make_reel.find_bin("ffmpeg"), str(expected))

    def test_load_codex_api_key_falls_back_to_home_openclaw(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            secret = home / "openclaw" / "member-provider.secret"
            secret.parent.mkdir(parents=True)
            secret.write_text("sk-test-member-secret\n", encoding="utf-8")

            with mock.patch.dict(os.environ, {"TOKEN_CODEX_API_KEY": ""}), mock.patch.object(
                make_reel, "OPENCLAW_DIR", home / "other"
            ), mock.patch.object(make_reel, "ROOT", home / "repo"), mock.patch.object(
                make_reel.Path, "home", return_value=home
            ):
                self.assertEqual(make_reel.load_codex_api_key(), "sk-test-member-secret")

    def test_fast_renderer_hook_and_subtitle_png_render_cleanly(self):
        font = VIDEO_FACTORY_DIR / "assets" / "fonts" / "BeVietnamPro-Bold.ttf"
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            hook_png = out_dir / "hook.png"
            sub_png = out_dir / "sub.png"
            hx, hy = fast_renderer._build_hook_png("Trợ lý AI 1-Click cho người Việt", 1080, 1920, font, hook_png)
            sx, sy = fast_renderer._build_subtitle_png("Kết nối Zalo cá nhân siêu nhanh", 1080, 1920, font, sub_png)
            self.assertTrue(hook_png.is_file() and hook_png.stat().st_size > 1000)
            self.assertTrue(sub_png.is_file() and sub_png.stat().st_size > 1000)
            self.assertGreater(sy, hy)
            self.assertGreaterEqual(hx, 0)
            self.assertGreaterEqual(sx, 0)

    def test_split_short_cues_prefers_comma_boundaries(self):
        chunks = fast_renderer._split_short_cues(
            [(0.0, 4.0, "Kết nối Zalo cá nhân, quét mã là chạy ngay.")],
            max_words=6,
        )
        texts = [c[2] for c in chunks]
        self.assertEqual(texts, ["Kết nối Zalo cá nhân,", "quét mã là chạy ngay."])


if __name__ == "__main__":
    unittest.main()
