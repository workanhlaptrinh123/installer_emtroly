import json
import sys
import tempfile
import unittest
from pathlib import Path


INSTALLER_DIR = Path(__file__).resolve().parents[1] / "installer"
sys.path.insert(0, str(INSTALLER_DIR))

from openclaw_merge import merge_openclaw_config  # noqa: E402


class OpenClawMergeTests(unittest.TestCase):
    def test_separate_bot_uses_explicit_group_allowlist_and_full_member_permissions(self):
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
            self.assertEqual(account["groupPolicy"], "allowlist")
            # groupAllowFrom controls allowed senders inside allowlisted groups -> ["*"] grants all group members access
            self.assertEqual(account["groupAllowFrom"], ["*"])
            self.assertEqual(list(account["groups"].keys()), ["-200"])
            self.assertEqual(account["dmPolicy"], "allowlist")
            agent_senders = data["agents"]["entries"]["video-creator"]["tools"]["toolsBySender"]
            self.assertIn("channel:telegram:100", agent_senders)
            self.assertIn("id:100", agent_senders)
            self.assertIn("*", agent_senders)

    def test_owner_list_preserves_emtroly_owners_and_grants_full_group_binding_on_shared_bot(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp)
            (state / "openclaw.json").write_text(
                json.dumps({
                    "commands": {"ownerAllowFrom": ["telegram:999"]},
                    "agents": {"entries": {"main": {"tools": {"toolsBySender": {
                        "channel:telegram:999": {"allow": ["*"]},
                        "id:999": {"allow": ["*"]},
                        "custom:key": {},
                        "*": {"deny": ["exec", "process"]},
                    }}}}},
                    "channels": {"telegram": {"defaultAccount": "emtroly", "accounts": {"emtroly": {"allowFrom": ["999"]}}}},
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
            self.assertEqual(data["commands"]["ownerAllowFrom"], ["telegram:999", "telegram:100", "telegram:200"])
            senders = data["agents"]["entries"]["main"]["tools"]["toolsBySender"]
            self.assertIn("channel:telegram:999", senders)
            self.assertIn("channel:telegram:100", senders)
            self.assertIn("id:200", senders)
            self.assertIn("custom:key", senders)
            # Shared main agent keeps wildcard deny for Zalo strangers while Telegram group -300 gets full-access peer binding
            self.assertEqual(senders["*"]["deny"], ["exec", "process"])
            self.assertIn("telegram-group-full", data["agents"]["entries"])
            peer_bindings = [
                b for b in data.get("bindings", [])
                if b.get("agentId") == "telegram-group-full"
                and (b.get("match") or {}).get("peer") == {"kind": "group", "id": "-300"}
            ]
            self.assertEqual(len(peer_bindings), 1)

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
            self.assertEqual(acc["groupAllowFrom"], ["*"])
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
            self.assertEqual(acc["groupAllowFrom"], ["*"])
            self.assertEqual(set(acc["groups"].keys()), {"-200", "-300"})
            for gid in ("-200", "-300"):
                self.assertIs(acc["groups"][gid]["requireMention"], False)
                self.assertEqual(acc["groups"][gid]["groupPolicy"], "allowlist")
                self.assertEqual(acc["groups"][gid]["tools"], {"allow": ["*"]})
                also_allow = acc["groups"][gid]["toolsBySender"]["*"]["alsoAllow"]
                self.assertIn("exec", also_allow)
                self.assertIn("process", also_allow)
                self.assertIn("group:fs", also_allow)

    def test_blank_bot_and_ids_automatically_fall_back_to_emtroly_defaults(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg_path = root / "openclaw.json"
            (root / "telegram.token").write_text("99999:EMTROLY_MAIN_TOKEN\n", encoding="utf-8")
            cfg_path.write_text(
                json.dumps(
                    {
                        "commands": {"ownerAllowFrom": ["telegram:6980864856"]},
                        "agents": {"entries": {"main": {"tools": {"profile": "full"}}}},
                        "channels": {
                            "telegram": {
                                "defaultAccount": "emtroly",
                                "accounts": {
                                    "emtroly": {
                                        "dmPolicy": "allowlist",
                                        "allowFrom": ["6980864856"],
                                        "groupPolicy": "allowlist",
                                        "groupAllowFrom": ["*"],
                                        "groups": {"-100555666777": {"groupPolicy": "allowlist", "requireMention": False}},
                                    }
                                },
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            # Even if separate_bot was requested without a token and owner_ids/group_ids were omitted,
            # it cleanly falls back to Em Tro Ly's bot, owners, and groups!
            merge_openclaw_config(
                state_dir=root,
                mode="separate_bot",
                bot_token="",
                owner_ids=[],
                group_ids=[],
                api_key="",
            )
            saved = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertNotIn("trolyvideo", saved["channels"]["telegram"]["accounts"])
            em_acc = saved["channels"]["telegram"]["accounts"]["emtroly"]
            self.assertEqual(em_acc["allowFrom"], ["6980864856"])
            self.assertIn("-100555666777", em_acc["groups"])
            self.assertIs(em_acc["groups"]["-100555666777"]["requireMention"], False)

    def test_video_factory_and_social_publisher_survive_winerror5_junctions_and_preserve_persona(self):
        import importlib.util
        import os
        import stat
        import subprocess

        repo_root = Path(__file__).resolve().parents[3]
        sp_path = repo_root / "modules" / "social-auto-publisher" / "installer" / "install_social_publisher.py"
        spec = importlib.util.spec_from_file_location("_test_social_pub_mod", str(sp_path))
        assert spec and spec.loader
        sp_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sp_mod)

        with tempfile.TemporaryDirectory(prefix="vf-sp-winerr5-") as td:
            root = Path(td)
            oc_dir = root / ".openclaw"
            ws_skills = oc_dir / "workspace" / "skills"
            ws_skills.mkdir(parents=True)
            (oc_dir / "workspace" / "AGENTS.md").write_text(
                "# Main Assistant\n<!-- emtroly-video-script-approval:start -->\n- Rule 1\n<!-- emtroly-video-script-approval:end -->\n",
                encoding="utf-8",
            )
            (oc_dir / "workspace" / "skills" / "tao-video-reel").mkdir(parents=True)
            (oc_dir / "workspace" / "skills" / "tao-video-reel" / "SKILL.md").write_text("# Reel Skill\n", encoding="utf-8")

            # Pre-seed dedicated Video Factory persona in workspace-video/AGENTS.md (as Step 3 does before Step 5 merge)
            ws_vid = oc_dir / "workspace-video"
            ws_vid.mkdir(parents=True)
            (ws_vid / "AGENTS.md").write_text("# Trợ Lý Video (OpenClaw Video Factory — Editor Pro)\n\nChuyên gia dựng video ngắn.\n", encoding="utf-8")

            # Broken junction + ACL-locked skill folder inside workspace/skills
            broken_tgt = root / "missing-junction-target"
            broken_tgt.mkdir()
            broken_link = ws_skills / "plugin-creator"
            if os.name == "nt":
                subprocess.run(["cmd", "/c", "mklink", "/J", str(broken_link), str(broken_tgt)], check=True, capture_output=True)
            else:
                broken_link.symlink_to(broken_tgt, target_is_directory=True)
            broken_tgt.rmdir()

            locked_sk = ws_skills / "skill-installer"
            locked_sk.mkdir()
            (locked_sk / "SKILL.md").write_text("# Locked\n", encoding="utf-8")
            if os.name == "nt":
                subprocess.run(["icacls", str(locked_sk), "/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)(F)"], check=False, capture_output=True)
            else:
                os.chmod(locked_sk, 0)

            (oc_dir / "openclaw.json").write_text(
                json.dumps({"agents": {"defaults": {}}, "channels": {"telegram": {"accounts": {"emtroly": {"allowFrom": ["100"]}}}}}),
                encoding="utf-8",
            )
            logged: list[str] = []
            try:
                bak = merge_openclaw_config(
                    state_dir=oc_dir,
                    mode="separate_bot",
                    bot_token="777888:VIDEO_FACTORY_SEPARATE_BOT_TOKEN_12345",
                    owner_ids=["100"],
                    group_ids=["-100222333"],
                    on_log=logged.append,
                )
                self.assertTrue(bak.is_file())
                self.assertTrue(any("Đã bỏ qua" in ln for ln in logged))
                # Dedicated Video Factory persona MUST be preserved while unified approval block is merged!
                vid_agents_txt = (ws_vid / "AGENTS.md").read_text(encoding="utf-8")
                self.assertIn("# Trợ Lý Video", vid_agents_txt)
                self.assertIn("emtroly-video-script-approval:start", vid_agents_txt)
                self.assertTrue((ws_vid / "skills" / "tao-video-reel" / "SKILL.md").is_file())

                # Now test Social Auto Publisher syncing over a Read-Only existing skill + syncing into workspace-video!
                ro_pub_sk = ws_skills / "core-social-publishing"
                ro_pub_sk.mkdir(parents=True)
                ro_md = ro_pub_sk / "SKILL.md"
                ro_md.write_text("# Old ReadOnly Skill\n", encoding="utf-8")
                os.chmod(ro_md, stat.S_IREAD)

                sp_target = root / "social-app"
                env_file = sp_mod.ensure_env_placeholder(sp_target)
                copied = sp_mod.sync_instance_skills_and_policy(oc_dir, sp_target, env_file)
                self.assertIn("core-social-publishing", copied)
                self.assertTrue((ws_skills / "core-social-publishing" / "SKILL.md").is_file())
                self.assertTrue((ws_vid / "skills" / "core-social-publishing" / "SKILL.md").is_file())
                self.assertIn("emtroly-social-auto-publisher:start", (ws_vid / "AGENTS.md").read_text(encoding="utf-8"))
            finally:
                if os.name == "nt":
                    subprocess.run(["icacls", str(locked_sk), "/reset", "/T", "/C"], check=False, capture_output=True)
                    if broken_link.exists() or broken_link.is_symlink():
                        subprocess.run(["cmd", "/c", "rmdir", str(broken_link)], check=False, capture_output=True)
                else:
                    try:
                        os.chmod(locked_sk, 0o755)
                    except OSError:
                        pass
                    broken_link.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
