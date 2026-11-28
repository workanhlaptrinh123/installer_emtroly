import sys
import unittest
from pathlib import Path


MODULE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE_DIR / "video_factory"))

from social.orchestrator import load_config  # noqa: E402


class SocialConnectorTests(unittest.TestCase):
    def test_missing_config_is_safe(self):
        with self.subTest(platform="social"):
            self.assertEqual(load_config(Path("C:/path-that-does-not-exist")), {})


if __name__ == "__main__":
    unittest.main()
