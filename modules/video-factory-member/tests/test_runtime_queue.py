import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


MODULE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE_DIR / "video_factory"))
sys.path.insert(0, str(MODULE_DIR / "installer"))

import install_engine  # noqa: E402
import runtime as vf_runtime  # noqa: E402
from job_queue import JobQueue  # noqa: E402
from runtime import RuntimePaths  # noqa: E402


class RuntimeQueueTests(unittest.TestCase):
    def test_submit_is_idempotent_and_claims_once(self):
        with tempfile.TemporaryDirectory() as temp:
            paths = RuntimePaths.from_state_dir(temp).ensure()
            queue = JobQueue(paths.queue_db)
            payload = {"job_id": "demo-job", "version": "v1", "scenes": [{"voice": "Xin chao"}]}
            first = queue.submit(payload)
            second = queue.submit(payload)
            self.assertEqual(first["id"], second["id"])
            claimed = queue.claim_next()
            self.assertEqual(claimed["status"], "RUNNING")
            self.assertIsNone(queue.claim_next())
            done = queue.finish(claimed["id"], "SUCCEEDED", {"ok": True})
            self.assertEqual(done["result"], {"ok": True})

    def test_runtime_writes_default_config_without_secrets(self):
        with tempfile.TemporaryDirectory() as temp:
            paths = RuntimePaths.from_state_dir(temp).ensure()
            paths.write_default_config()
            data = json.loads(paths.config_file.read_text(encoding="utf-8"))
            self.assertEqual(data["schema_version"], 1)
            self.assertNotIn("token", paths.config_file.read_text(encoding="utf-8").lower())

    def test_runtime_from_env_prefers_windows_home_openclaw_when_present(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            win_oc = home / "openclaw"
            win_oc.mkdir(parents=True)
            (win_oc / "openclaw.json").write_text("{}", encoding="utf-8")

            fake_runtime_file = home / "elsewhere" / "runtime.py"
            fake_runtime_file.parent.mkdir(parents=True)
            fake_runtime_file.write_text("", encoding="utf-8")

            with (
                mock.patch.dict(os.environ, {"OPENCLAW_STATE_DIR": "", "OPENCLAW_ROOT": ""}, clear=False),
                mock.patch.object(vf_runtime, "__file__", str(fake_runtime_file)),
                mock.patch.object(vf_runtime.Path, "home", return_value=home),
            ):
                resolved = vf_runtime.runtime_from_env()
                self.assertEqual(resolved.state_dir, win_oc.resolve())

    def test_sync_brand_logo_preserves_existing_on_store_update(self):
        with tempfile.TemporaryDirectory() as temp:
            vf_dir = Path(temp) / "video-factory"
            brand_cfg = vf_dir / "config" / "brand.json"
            brand_cfg.parent.mkdir(parents=True)
            existing = {"enabled": True, "logo_path": "C:/brand/logo.png"}
            brand_cfg.write_text(json.dumps(existing), encoding="utf-8")

            install_engine._sync_brand_logo_config(
                vf_dir=vf_dir,
                brand_logo_enabled=False,
                brand_logo_path="",
                preserve_existing=True,
                on_log=lambda _msg: None,
            )
            saved = json.loads(brand_cfg.read_text(encoding="utf-8"))
            self.assertEqual(saved, existing)

    def test_pro_skill_and_agents_templates_enforce_state_dir_and_worker_once(self):
        skill_text = (MODULE_DIR / "skills" / "tao-video-reel" / "SKILL.md").read_text(encoding="utf-8")
        agents_text = (MODULE_DIR / "skills" / "tao-video-reel" / "AGENTS.md").read_text(encoding="utf-8")
        for doc in (skill_text, agents_text):
            self.assertIn('--state-dir "{{OPENCLAW_STATE_DIR}}"', doc)
            self.assertIn("worker.py", doc)
            self.assertIn("--once", doc)
            self.assertIn('"pro"', doc)
            self.assertIn("show_chapters", doc)
            self.assertIn("lower_third", doc)

    def test_repair_mojibake_tree_heals_powershell_cp1252_vietnamese(self):
        import make_reel
        original = {
            "title": "3 lợi ích thực tế khi tự động hóa văn phòng bằng AI",
            "tag": "MẸO TỰ ĐỘNG HÓA",
            "scenes": [{"text": "AI TỐI ƯU VĂN PHÒNG", "voice": "Nhanh hơn · Chính xác hơn"}],
        }
        corrupted_single = {
            "title": original["title"].encode("utf-8").decode("latin-1"),
            "tag": original["tag"].encode("utf-8").decode("latin-1"),
            "scenes": [{"text": original["scenes"][0]["text"].encode("utf-8").decode("latin-1"), "voice": original["scenes"][0]["voice"]}],
        }
        self.assertEqual(make_reel._repair_mojibake_tree(corrupted_single), original)
        self.assertEqual(make_reel._repair_mojibake_tree(original), original)


if __name__ == "__main__":
    unittest.main()
