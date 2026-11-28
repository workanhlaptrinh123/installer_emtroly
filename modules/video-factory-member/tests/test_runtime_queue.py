import json
import sys
import tempfile
import unittest
from pathlib import Path


MODULE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE_DIR / "video_factory"))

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


if __name__ == "__main__":
    unittest.main()
