"""Tests for Kho ung dung 3-slot API key (.env) storage, updates, and Video Factory .env merging."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "unix-installer"))
sys.path.insert(0, str(ROOT / "modules" / "video-factory-member" / "installer"))

import store_env  # noqa: E402
import install_engine as vf_install_engine  # noqa: E402


class StoreEnvTests(unittest.TestCase):
    def test_catalog_every_app_has_three_api_key_slots(self):
        catalog_path = ROOT / "profiles" / "apps-catalog.json"
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        apps = catalog.get("apps") or []
        self.assertGreaterEqual(len(apps), 6)
        for app in apps:
            for field in ("api_keys", "base_urls"):
                entries = app.get(field)
                self.assertIsInstance(entries, list, f"Missing {field} for {app.get('id')}")
                self.assertEqual(len(entries), 3, f"Expected 3 {field} for {app.get('id')}")
                for item in entries:
                    self.assertRegex(str(item.get("env_key") or ""), store_env.ENV_KEY_RE)
                    self.assertTrue(str(item.get("label") or "").strip())
            all_names = [str(k.get("env_key") or "") for k in app["api_keys"] + app["base_urls"]]
            self.assertEqual(len(set(all_names)), 6, f"Duplicate env_key defaults across keys/urls in {app.get('id')}")

        # Fallback to 3 slots each even for minimal custom catalog entries
        fallback_specs = store_env.normalize_app_api_key_specs({"id": "future-custom-app"})
        self.assertEqual([s["env_key"] for s in fallback_specs], ["API_KEY_1", "API_KEY_2", "API_KEY_3"])
        fallback_urls = store_env.normalize_app_base_url_specs({"id": "future-custom-app"})
        self.assertEqual([s["env_key"] for s in fallback_urls], ["BASE_URL_1", "BASE_URL_2", "BASE_URL_3"])

    def test_save_reload_update_rename_and_clear_per_app_env(self):
        catalog = json.loads((ROOT / "profiles" / "apps-catalog.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory(prefix="emtroly-store-env-") as td:
            fake_home = Path(td)
            for app in catalog["apps"]:
                state0 = store_env.read_app_env_state(app, home=fake_home)
                self.assertFalse(state0["exists"])
                self.assertEqual(len(state0["slots"]), 3)
                self.assertEqual(state0["configured_count"], 0)

                saved1 = store_env.save_app_env_slots(
                    app,
                    [
                        {"key_name": state0["slots"][0]["key_name"], "key_value": f"val1-{app['id']}"},
                        {"key_name": state0["slots"][1]["key_name"], "key_value": "val 2 with #hash"},
                        {"key_name": state0["slots"][2]["key_name"], "key_value": ""},
                    ],
                    previous_slot_names=state0["loaded_slot_names"],
                    url_slots=[
                        {"key_name": state0["url_slots"][0]["key_name"], "key_value": f"https://{app['id']}.example.com/v1"},
                        {"key_name": state0["url_slots"][1]["key_name"], "key_value": ""},
                        {"key_name": state0["url_slots"][2]["key_name"], "key_value": "http://127.0.0.1:8080"},
                    ],
                    previous_url_slot_names=state0["loaded_url_slot_names"],
                    home=fake_home,
                )
                self.assertEqual(saved1["configured_count"], 2)
                self.assertEqual(saved1["configured_url_count"], 2)
                env_file = Path(saved1["env_path"])
                self.assertTrue(env_file.is_file())
                env_text = env_file.read_text(encoding="utf-8")
                self.assertNotIn("\ufeff", env_text)
                self.assertNotIn("\r", env_text)
                if os.name == "posix":
                    self.assertEqual(env_file.stat().st_mode & 0o777, 0o600)

                # Verify value update AND key rename remove old key/url while preserving unrelated entries
                env_file.write_text(env_text + "UNRELATED_SECRET=keep-me-forever\n", encoding="utf-8")
                old_slot0 = saved1["slots"][0]["key_name"]
                old_url0 = saved1["url_slots"][0]["key_name"]
                renamed_slot0 = "CUSTOM_RENAMED_KEY_1"
                renamed_url0 = "CUSTOM_RENAMED_URL_1"
                saved2 = store_env.save_app_env_slots(
                    app,
                    [
                        {"key_name": renamed_slot0, "key_value": "updated-code-999"},
                        {"key_name": saved1["slots"][1]["key_name"], "key_value": ""},
                        {"key_name": saved1["slots"][2]["key_name"], "key_value": "third-secret-abc"},
                    ],
                    previous_slot_names=saved1["loaded_slot_names"],
                    url_slots=[
                        {"key_name": renamed_url0, "key_value": "https://renamed-endpoint.example/v2"},
                        {"key_name": saved1["url_slots"][1]["key_name"], "key_value": "https://second-endpoint.example/v1"},
                        {"key_name": saved1["url_slots"][2]["key_name"], "key_value": ""},
                    ],
                    previous_url_slot_names=saved1["loaded_url_slot_names"],
                    home=fake_home,
                )
                self.assertEqual(saved2["configured_count"], 2)
                self.assertEqual(saved2["configured_url_count"], 2)
                env_dict = store_env.load_app_env_dict(app, home=fake_home)
                self.assertNotIn(old_slot0, env_dict)
                self.assertNotIn(old_url0, env_dict)
                self.assertEqual(env_dict[renamed_slot0], "updated-code-999")
                self.assertEqual(env_dict[renamed_url0], "https://renamed-endpoint.example/v2")
                self.assertEqual(env_dict[saved1["url_slots"][1]["key_name"]], "https://second-endpoint.example/v1")
                self.assertNotIn(saved1["url_slots"][2]["key_name"], env_dict)
                self.assertNotIn(saved1["slots"][1]["key_name"], env_dict)
                self.assertEqual(env_dict[saved1["slots"][2]["key_name"]], "third-secret-abc")
                self.assertEqual(env_dict["UNRELATED_SECRET"], "keep-me-forever")

                # Re-reading from disk restores both renamed API key & Base URL slot names & values
                reloaded = store_env.read_app_env_state(app, home=fake_home)
                self.assertEqual(reloaded["slots"][0]["key_name"], renamed_slot0)
                self.assertEqual(reloaded["slots"][0]["key_value"], "updated-code-999")
                self.assertEqual(reloaded["url_slots"][0]["key_name"], renamed_url0)
                self.assertEqual(reloaded["url_slots"][0]["key_value"], "https://renamed-endpoint.example/v2")
                self.assertEqual(reloaded["slots"][1]["key_value"], "")
                self.assertEqual(reloaded["slots"][2]["key_value"], "third-secret-abc")
                self.assertEqual(reloaded["url_slots"][2]["key_value"], "")

    def test_validation_rejects_bad_names_duplicates_and_newlines(self):
        with tempfile.TemporaryDirectory(prefix="emtroly-store-val-") as td:
            fake_home = Path(td)
            app = {"id": "codex-cli", "api_keys": []}
            with self.assertRaises(ValueError):
                store_env.save_app_env_slots(
                    app,
                    [
                        {"key_name": "1BAD_NAME", "key_value": "abc"},
                        {"key_name": "KEY_2", "key_value": ""},
                        {"key_name": "KEY_3", "key_value": ""},
                    ],
                    home=fake_home,
                )
            with self.assertRaises(ValueError):
                store_env.save_app_env_slots(
                    app,
                    [
                        {"key_name": "SAME_KEY", "key_value": "abc"},
                        {"key_name": "same_key", "key_value": "def"},
                        {"key_name": "KEY_3", "key_value": ""},
                    ],
                    home=fake_home,
                )
            with self.assertRaises(ValueError):
                store_env.save_app_env_slots(
                    app,
                    [
                        {"key_name": "GOOD_KEY", "key_value": "line1\nline2"},
                        {"key_name": "KEY_2", "key_value": ""},
                        {"key_name": "KEY_3", "key_value": ""},
                    ],
                    home=fake_home,
                )
            with self.assertRaises(ValueError):
                store_env.save_app_env_slots(
                    app,
                    [
                        {"key_name": "", "key_value": "secret-without-name"},
                        {"key_name": "KEY_2", "key_value": ""},
                        {"key_name": "KEY_3", "key_value": ""},
                    ],
                    home=fake_home,
                )
            with self.assertRaises(ValueError):
                store_env.save_app_env_slots(
                    app,
                    [
                        {"key_name": "KEY_1", "key_value": "abc"},
                        {"key_name": "KEY_2", "key_value": ""},
                        {"key_name": "KEY_3", "key_value": ""},
                    ],
                    url_slots=[
                        {"key_name": "URL_1", "key_value": "ftp://invalid-scheme.local"},
                        {"key_name": "URL_2", "key_value": ""},
                        {"key_name": "URL_3", "key_value": ""},
                    ],
                    home=fake_home,
                )
            with self.assertRaises(ValueError):
                store_env.save_app_env_slots(
                    app,
                    [
                        {"key_name": "SHARED_CONFLICT", "key_value": "abc"},
                        {"key_name": "KEY_2", "key_value": ""},
                        {"key_name": "KEY_3", "key_value": ""},
                    ],
                    url_slots=[
                        {"key_name": "shared_conflict", "key_value": "https://example.com"},
                        {"key_name": "URL_2", "key_value": ""},
                        {"key_name": "URL_3", "key_value": ""},
                    ],
                    home=fake_home,
                )

    def test_video_factory_env_merge_preserves_custom_keys_and_migrates_staging(self):
        with tempfile.TemporaryDirectory(prefix="emtroly-vf-merge-") as td:
            root = Path(td)
            staging_env = root / "staging" / ".env"
            staging_env.parent.mkdir(parents=True, exist_ok=True)
            staging_env.write_text(
                "# emtroly-slots: PEXELS_API_KEY,CUSTOM_VIDEO_KEY,ELEVENLABS_API_KEY\n"
                "# emtroly-url-slots: OPENAI_BASE_URL,ELEVENLABS_BASE_URL,EXTERNAL_BASE_URL_3\n"
                "PEXELS_API_KEY=px-staging-111\n"
                "CUSTOM_VIDEO_KEY=custom-222\n"
                "OPENAI_BASE_URL=https://custom-vf-proxy.example/v1\n",
                encoding="utf-8",
            )
            vf_env = root / "video-factory" / ".env"

            # First install migrates staging keys & Base URLs + adds TOKEN_CODEX_API_KEY without losing anything
            ok1 = vf_install_engine.merge_video_factory_env_file(
                env_path=vf_env,
                codex_api_key="sk-codex-initial",
                pixabay_key="",
                seed_path=staging_env,
            )
            self.assertTrue(ok1)
            txt1 = vf_env.read_text(encoding="utf-8")
            self.assertIn("# emtroly-slots: PEXELS_API_KEY,CUSTOM_VIDEO_KEY,ELEVENLABS_API_KEY", txt1)
            self.assertIn("# emtroly-url-slots: OPENAI_BASE_URL,ELEVENLABS_BASE_URL,EXTERNAL_BASE_URL_3", txt1)
            self.assertIn("PEXELS_API_KEY=px-staging-111", txt1)
            self.assertIn("CUSTOM_VIDEO_KEY=custom-222", txt1)
            self.assertIn("OPENAI_BASE_URL=https://custom-vf-proxy.example/v1", txt1)
            self.assertIn("TOKEN_CODEX_API_KEY=sk-codex-initial", txt1)

            # Subsequent update updates TOKEN_CODEX_API_KEY & preserves all 3-slot keys and Base URLs untouched
            ok2 = vf_install_engine.merge_video_factory_env_file(
                env_path=vf_env,
                codex_api_key="sk-codex-rotated",
                pixabay_key="pix-new-333",
                seed_path=staging_env,
            )
            self.assertTrue(ok2)
            doc2 = store_env.parse_env_document(vf_env.read_text(encoding="utf-8"))
            self.assertEqual(doc2["slot_meta"], ["PEXELS_API_KEY", "CUSTOM_VIDEO_KEY", "ELEVENLABS_API_KEY"])
            self.assertEqual(doc2["url_slot_meta"], ["OPENAI_BASE_URL", "ELEVENLABS_BASE_URL", "EXTERNAL_BASE_URL_3"])
            vals2 = doc2["values"]
            self.assertEqual(vals2["PEXELS_API_KEY"], "px-staging-111")
            self.assertEqual(vals2["CUSTOM_VIDEO_KEY"], "custom-222")
            self.assertEqual(vals2["OPENAI_BASE_URL"], "https://custom-vf-proxy.example/v1")
            self.assertEqual(vals2["TOKEN_CODEX_API_KEY"], "sk-codex-rotated")
            self.assertEqual(vals2["PIXABAY_API_KEY"], "pix-new-333")

    def test_unix_gui_branding_and_build_hidden_import(self):
        gui_text = (ROOT / "unix-installer" / "gui.py").read_text(encoding="utf-8")
        self.assertNotIn("Trợ lý OpenClaw", gui_text)
        self.assertNotIn("trợ lý OpenClaw", gui_text)
        self.assertIn("import store_env", gui_text)
        build_sh = (ROOT / "build-unix-installer.sh").read_text(encoding="utf-8")
        self.assertIn("--hidden-import store_env", build_sh)
        compile(gui_text, str(ROOT / "unix-installer" / "gui.py"), "exec")


if __name__ == "__main__":
    unittest.main()
