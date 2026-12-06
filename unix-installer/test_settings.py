import tempfile
import unittest
from pathlib import Path

import configuration
import settings


def sample():
    return {"member": "member01", "assistant_name": "Assistant", "owner_ids": "12345,67890",
            "group_id": "-12345", "telegram_token": "123456:" + "x" * 30,
            "ai_api_key": "test-only-key", "model": "gpt-6.2-sol",
            "base_url": "https://example.com/v1", "gateway_port": "0",
            "qr_owner_id": "12345", "accept_full_access": True}


class SettingsTests(unittest.TestCase):
    def test_valid_settings(self):
        result = settings.validate(sample())
        self.assertEqual(result["owner_ids"], ["12345", "67890"])
        self.assertEqual(result["gateway_port"], 0)

    def test_optional_empty_group_id_is_valid_and_omits_empty_group_key(self):
        for raw_grp in ("", "   "):
            data = sample()
            data["group_id"] = raw_grp
            normalized = settings.normalize(data)
            self.assertEqual(normalized["group_id"], "")
            validated = settings.validate(normalized)
            self.assertEqual(validated["group_id"], "")
            cfg_root = Path(tempfile.gettempdir()).resolve() / "emtroly-test"
            cfg = configuration.create_config(validated, cfg_root, 19789)
            groups_map = cfg["channels"]["telegram"]["accounts"]["member01"]["groups"]
            self.assertEqual(groups_map, {})
            self.assertNotIn("", groups_map)

    def test_each_unsafe_setting_is_rejected(self):
        cases = {"member": "../x", "assistant_name": "", "owner_ids": "*",
                 "group_id": "123", "telegram_token": "bad", "ai_api_key": "",
                 "model": "latest", "base_url": "http://example.com",
                 "gateway_port": "22", "qr_owner_id": "9999", "accept_full_access": False}
        for name, value in cases.items():
            with self.subTest(name=name):
                data = sample()
                data[name] = value
                with self.assertRaises(ValueError):
                    settings.validate(data)

    def test_untrusted_url_and_duplicate_owners_rejected(self):
        for url in ("https://user:pass@example.com", "https://example.com/?token=x", "https://exam\nple.com",
                    "https://example.com:bad", "https://example.com/#frag"):
            data = sample()
            data["base_url"] = url
            with self.subTest(url=url), self.assertRaises(ValueError):
                settings.validate(data)
        data = sample()
        data["owner_ids"] = "12345,12345"
        with self.assertRaises(ValueError):
            settings.validate(data)
        data = sample()
        data["member"] = "a" * 58
        with self.assertRaises(ValueError):
            settings.validate(data)

    def test_secrets_not_in_validation_errors(self):
        data = sample()
        data["telegram_token"] = "invalid secret token"
        with self.assertRaises(ValueError) as error:
            settings.validate(data)
        self.assertNotIn("invalid secret token", str(error.exception))

    def test_optional_empty_telegram_and_fixed_emtroly_gateway_token(self):
        data = sample()
        data["telegram_token"] = ""
        data["owner_ids"] = ""
        data["group_id"] = ""
        data["qr_owner_id"] = ""
        data["configure_zalo"] = True
        normalized = settings.normalize(data)
        validated = settings.validate(normalized)
        self.assertEqual(validated["telegram_token"], "")
        self.assertEqual(validated["owner_ids"], [])
        self.assertEqual(validated["qr_owner_id"], "")
        self.assertEqual(validated["gateway_token"], "emtroly")

        cfg_root = Path(tempfile.gettempdir()).resolve() / "emtroly-no-tg-test"
        cfg = configuration.create_config(validated, cfg_root, 19789)
        self.assertEqual(cfg["gateway"]["auth"], {"mode": "token", "token": "emtroly"})
        self.assertNotIn("channels", cfg)
        self.assertNotIn("bindings", cfg)
        self.assertNotIn("approvals", cfg)
        self.assertNotIn("toolsBySender", cfg["agents"]["entries"]["main"]["tools"])

        # Providing Telegram token without owner_ids is still rejected
        missing_owners = sample()
        missing_owners["owner_ids"] = ""
        with self.assertRaisesRegex(ValueError, "invalid-owners"):
            settings.validate(missing_owners)

        # Overriding gateway_token away from emtroly is rejected
        bad_gw_tok = sample()
        bad_gw_tok["gateway_token"] = "not-emtroly"
        with self.assertRaisesRegex(ValueError, "invalid-gateway-token"):
            settings.validate(bad_gw_tok)


if __name__ == "__main__":
    unittest.main()
