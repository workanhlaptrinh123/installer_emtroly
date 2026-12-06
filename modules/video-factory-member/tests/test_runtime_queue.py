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
            # Bumping version (v2) creates a new queued job; modifying payload on v1 re-queues cleanly
            v2 = queue.submit({"job_id": "demo-job", "version": "v2", "scenes": [{"voice": "Xin chao v2"}]})
            self.assertNotEqual(first["id"], v2["id"])
            self.assertEqual(v2["status"], "QUEUED")
            requeued = queue.submit({"job_id": "demo-job", "version": "v1", "scenes": [{"voice": "Da chinh sua"}]})
            self.assertEqual(requeued["id"], first["id"])
            self.assertEqual(requeued["status"], "QUEUED")
            self.assertIsNone(requeued["result"])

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
            "title": "3 lợi ích khi dùng điện thoại đúng cách",
            "tag": "SỨC KHỎE SỐ",
            "scenes": [
                {
                    "text": "01 · BẢO VỆ MẮT VÀ CỔ",
                    "voice": "Một: bảo vệ mắt và cổ.",
                    "stat": {"value": "20 phút", "label": "Nghỉ mắt một lần"},
                    "lower_third": {"title": "Thói Quen Số Lành Mạnh", "subtitle": "Sức khỏe · Tập trung · Ngủ ngon"},
                },
                {
                    "text": "03 · NGỦ NGON HƠN",
                    "voice": "Ba: ngủ ngon hơn.",
                    "stat": {"value": "30 phút", "label": "Không màn hình trước ngủ"},
                },
            ],
        }

        def ps51_corrupt(s: str) -> str:
            raw = s.encode("utf-8")
            return "".join(bytes([b]).decode("cp1252") if b not in (0x81, 0x8D, 0x8F, 0x90, 0x9D) else chr(b) for b in raw)

        corrupted_single = {
            "title": ps51_corrupt(original["title"]),
            "tag": ps51_corrupt(original["tag"]),
            "scenes": [
                {
                    "text": ps51_corrupt(original["scenes"][0]["text"]),
                    "voice": original["scenes"][0]["voice"],
                    "stat": {
                        "value": ps51_corrupt("20 phút"),
                        "label": ps51_corrupt("Nghỉ mắt một lần"),
                    },
                    "lower_third": {
                        "title": ps51_corrupt("Thói Quen Số Lành Mạnh"),
                        "subtitle": ps51_corrupt("Sức khỏe · Tập trung · Ngủ ngon"),
                    },
                },
                {
                    "text": ps51_corrupt(original["scenes"][1]["text"]),
                    "voice": original["scenes"][1]["voice"],
                    "stat": {
                        "value": ps51_corrupt("30 phút"),
                        "label": ps51_corrupt("Không màn hình trước ngủ"),
                    },
                },
            ],
        }
        self.assertEqual(corrupted_single["scenes"][0]["stat"]["value"], "20 ph\u00c3\u00bat")
        self.assertEqual(make_reel._repair_mojibake_tree(corrupted_single), original)
        self.assertEqual(make_reel._repair_mojibake_tree(original), original)
        self.assertEqual(make_reel._find_encoding_defects(original), [])

        # Exhaustive check across all 134 Vietnamese lowercase + uppercase characters (single + double + mixed)
        viet_chars = "àáảãạăằắẳẵặâầấẩẫậđèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵ"
        viet_chars += viet_chars.upper()
        for ch in viet_chars:
            sample = f"20 {ch}t"
            c1 = ps51_corrupt(sample)
            c2 = ps51_corrupt(c1)
            self.assertEqual(make_reel._repair_mojibake_tree(c1), sample)
            self.assertEqual(make_reel._repair_mojibake_tree(c2), sample)

        # Mixed clean + mojibake in the same string and clean uppercase edge cases
        self.assertEqual(make_reel._repair_mojibake_tree("20 ph\u00c3\u00bat \u2014 Ngh\u1ec9 m\u1eaft"), "20 phút — Nghỉ mắt")
        for clean_edge in ("CHỌN “NHẬP MÃ” NGAY", "PHƯƠNG ÁN “CÓ”", "1080×1920 · ±2.0s · 100°C · café"):
            self.assertEqual(make_reel._repair_mojibake_tree(clean_edge), clean_edge)

    def test_one_time_script_approval_gate_blocks_unapproved_and_unlocks_on_approved(self):
        import subprocess
        with tempfile.TemporaryDirectory() as temp:
            tmp_dir = Path(temp)
            state_dir = tmp_dir / "openclaw"
            paths = RuntimePaths.from_state_dir(state_dir).ensure()
            script_path = paths.scripts_in / "gate-demo-v1.json"
            script_path.write_text(
                json.dumps(
                    {
                        "job_id": "gate-demo",
                        "version": "v1",
                        "title": "3 bước làm việc sâu",
                        "target_duration": 15,
                        "scenes": [
                            {"voice": "Bước một: chọn việc quan trọng nhất trong ngày.", "text": "CHỌN 1 VIỆC"},
                            {"voice": "Bước hai: tắt thông báo trong hai mươi lăm phút.", "stat": {"value": "25 phút", "label": "Tập trung"}},
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            make_reel_py = MODULE_DIR / "video_factory" / "make_reel.py"
            job_queue_py = MODULE_DIR / "video_factory" / "job_queue.py"
            env = {**os.environ, "PYTHONUTF8": "1", "OPENCLAW_STATE_DIR": str(state_dir)}
            env.pop("VIDEO_FACTORY_AUTO_APPROVE", None)

            # 1) --draft-only returns formatted script immediately with exit 0
            r_draft = subprocess.run(
                [sys.executable, "-X", "utf8", str(make_reel_py), "--script", str(script_path), "--draft-only"],
                capture_output=True, text=True, encoding="utf-8", env=env, check=False,
            )
            self.assertEqual(r_draft.returncode, 0, r_draft.stderr)
            draft_out = json.loads(r_draft.stdout)
            self.assertTrue(draft_out["ok"])
            self.assertEqual(draft_out["stage"], "draft-ready")
            self.assertIn("KỊCH BẢN VIDEO NGẮN AI", draft_out["formatted_script"])
            self.assertIn("25 phút", draft_out["formatted_script"])

            # 2) Calling --review-only WITHOUT approval is blocked (exit 2, awaiting-script-approval)
            r_blocked = subprocess.run(
                [sys.executable, "-X", "utf8", str(make_reel_py), "--script", str(script_path), "--review-only"],
                capture_output=True, text=True, encoding="utf-8", env=env, check=False,
            )
            self.assertEqual(r_blocked.returncode, 2)
            blocked_out = json.loads(r_blocked.stdout)
            self.assertFalse(blocked_out["ok"])
            self.assertEqual(blocked_out["stage"], "awaiting-script-approval")

            # 3) Calling job_queue.py submit WITHOUT approval is also blocked (exit 2)
            q_blocked = subprocess.run(
                [sys.executable, "-X", "utf8", str(job_queue_py), "submit", "--state-dir", str(state_dir), "--payload", str(script_path)],
                capture_output=True, text=True, encoding="utf-8", env=env, check=False,
            )
            self.assertEqual(q_blocked.returncode, 2)

            # 4) Passing --approved persists approved=true and unlocks queue submission cleanly
            q_ok = subprocess.run(
                [sys.executable, "-X", "utf8", str(job_queue_py), "submit", "--approved", "--state-dir", str(state_dir), "--payload", str(script_path)],
                capture_output=True, text=True, encoding="utf-8", env=env, check=False,
            )
            self.assertEqual(q_ok.returncode, 0, q_ok.stderr)
            saved_doc = json.loads(script_path.read_text(encoding="utf-8"))
            self.assertIs(saved_doc.get("approved"), True)


if __name__ == "__main__":
    unittest.main()
