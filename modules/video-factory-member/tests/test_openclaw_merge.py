import json
import sys
import tempfile
import unittest
from pathlib import Path


INSTALLER_DIR = Path(__file__).resolve().parents[1] / "installer"
sys.path.insert(0, str(INSTALLER_DIR))

from openclaw_merge import merge_openclaw_config  # noqa: E402


class OpenClawMergeTests(unittest.TestCase):
    def test_separate_bot_uses_explicit_group_allowlist(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp)
            (state / "openclaw.json").write_text(
                json.dumps({"agents": {"defaults": {}}, "channels": {"telegram": {}}}),
                encoding="utf-8",
            )
            merge_openclaw_config(
                state_dir=state,
                mode="separate_bot",
                bot_token="123:token",
                owner_ids=["100"],
                group_ids=["-200"],
                api_key="",
            )
            data = json.loads((state / "openclaw.json").read_text(encoding="utf-8"))
            account = data["channels"]["telegram"]["accounts"]["trolyvideo"]
            self.assertEqual(account["allowFrom"], ["100"])
            self.assertEqual(account["groupAllowFrom"], ["-200"])
            self.assertEqual(account["dmPolicy"], "allowlist")
            agent_senders = data["agents"]["entries"]["video-creator"]["tools"]["toolsBySender"]
            self.assertIn("channel:telegram:100", agent_senders)
            self.assertIn("id:100", agent_senders)

    def test_owner_list_accepts_multiple_values_and_replaces_previous_sender_keys(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp)
            (state / "openclaw.json").write_text(
                json.dumps({
                    "agents": {"entries": {"main": {"tools": {"toolsBySender": {
                        "channel:telegram:999": {}, "id:999": {}, "custom:key": {}
                    }}}}},
                    "channels": {"telegram": {"accounts": {"main": {}}}},
                }),
                encoding="utf-8",
            )
            merge_openclaw_config(
                state_dir=state,
                mode="existing_bot",
                bot_token="",
                owner_ids=["100", "200", "100"],
                group_ids=["-300", "-300"],
                api_key="",
            )
            data = json.loads((state / "openclaw.json").read_text(encoding="utf-8"))
            self.assertEqual(data["commands"]["ownerAllowFrom"], ["telegram:100", "telegram:200"])
            senders = data["agents"]["entries"]["main"]["tools"]["toolsBySender"]
            self.assertNotIn("channel:telegram:999", senders)
            self.assertIn("channel:telegram:100", senders)
            self.assertIn("id:200", senders)
            self.assertIn("custom:key", senders)


    def test_existing_bot_multi_group_sets_require_mention_false_on_all_declared_groups(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg_path = root / "openclaw.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "agents": {"entries": {"main": {"tools": {"profile": "full"}}}},
                        "channels": {
                            "telegram": {
                                "accounts": {
                                    "default": {
                                        "allowFrom": ["100"],
                                        "groups": {
                                            "-100": {"groupPolicy": "allowlist", "requireMention": True}
                                        },
                                    }
                                }
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            out_path = merge_openclaw_config(
                state_dir=root,
                mode="existing_bot",
                bot_token="",
                owner_ids=["100"],
                api_key="",
                group_ids=["-200", "-300"],
            )
            self.assertTrue(out_path.is_file())
            self.assertEqual(out_path.parent, root)
            saved = json.loads(cfg_path.read_text(encoding="utf-8"))
            acc = saved["channels"]["telegram"]["accounts"]["default"]
            self.assertEqual(acc["groupAllowFrom"], ["-200", "-300"])
            self.assertEqual(set(acc["groups"].keys()), {"-100", "-200", "-300"})
            for gid in ("-100", "-200", "-300"):
                self.assertIs(acc["groups"][gid]["requireMention"], False)
                self.assertEqual(acc["groups"][gid]["groupPolicy"], "allowlist")
            self.assertNotIn("*", acc["groups"])

    def test_separate_bot_multi_group_populates_groups_with_require_mention_false(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg_path = root / "openclaw.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "agents": {"entries": {"main": {"tools": {"profile": "full"}}}},
                        "channels": {"telegram": {"accounts": {"default": {"allowFrom": ["100"]}}}},
                    }
                ),
                encoding="utf-8",
            )
            out_path = merge_openclaw_config(
                state_dir=root,
                mode="separate_bot",
                bot_token="12345:TEST_TOKEN_SECRET_VALUE",
                owner_ids=["100"],
                api_key="sk-test",
                group_ids=["-200", "-300"],
            )
            self.assertTrue(out_path.is_file())
            self.assertEqual(out_path.parent, root)
            saved = json.loads(cfg_path.read_text(encoding="utf-8"))
            acc = saved["channels"]["telegram"]["accounts"]["trolyvideo"]
            self.assertEqual(acc["groupAllowFrom"], ["-200", "-300"])
            self.assertEqual(set(acc["groups"].keys()), {"-200", "-300"})
            for gid in ("-200", "-300"):
                self.assertIs(acc["groups"][gid]["requireMention"], False)
                self.assertEqual(acc["groups"][gid]["groupPolicy"], "allowlist")
                self.assertEqual(acc["groups"][gid]["tools"], {"allow": ["*"]})
                self.assertEqual(acc["groups"][gid]["toolsBySender"]["*"]["alsoAllow"], ["exec", "process"])


if __name__ == "__main__":
    unittest.main()
