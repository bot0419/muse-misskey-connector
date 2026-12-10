import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from misskey_core import ConfigError, config_from_dict, load_config

VALID = {
    "instance": {"host": "misskey.example.com"},
    "account": {"username": "mybot"},
    "owner": {"user_id": "9owner123"},
    "credentials": {"http": "custom.misskey-example", "stream": "custom.misskey-example-stream"},
    "paths": {"state_dir": "./state"},
    "behavior": {"direct_reply_owner": True, "reply_language": "zh-TW"},
}


class TestConfigValid(unittest.TestCase):
    def test_full_config(self):
        cfg = config_from_dict(VALID, base_dir=Path("/tmp/connector"))
        self.assertEqual(cfg.host, "misskey.example.com")
        self.assertEqual(cfg.username, "mybot")
        self.assertEqual(cfg.owner_user_id, "9owner123")
        self.assertEqual(cfg.http_credential, "custom.misskey-example")
        self.assertEqual(cfg.stream_credential, "custom.misskey-example-stream")
        self.assertEqual(cfg.state_dir, Path("/tmp/connector/state"))
        self.assertTrue(cfg.direct_reply_owner)
        self.assertEqual(cfg.reply_language, "zh-TW")
        self.assertEqual(cfg.api_base, "https://misskey.example.com/api")
        self.assertEqual(cfg.queue_file.name, "stream-events.jsonl")
        self.assertEqual(cfg.state_file.name, "stream-state.json")
        self.assertEqual(cfg.status_file.name, "stream-status.json")

    def test_defaults(self):
        cfg = config_from_dict(
            {
                "instance": {"host": "example.org"},
                "account": {"username": "bot"},
                "owner": {"user_id": "u1"},
            },
            base_dir=Path("/tmp/connector"),
        )
        self.assertEqual(cfg.http_credential, "custom.misskey")
        self.assertEqual(cfg.stream_credential, "custom.misskey-stream")
        self.assertEqual(cfg.state_dir, Path("/tmp/connector/state"))
        self.assertTrue(cfg.direct_reply_owner)
        self.assertEqual(cfg.reply_language, "en")

    def test_absolute_state_dir(self):
        data = json.loads(json.dumps(VALID))
        data["paths"]["state_dir"] = "/var/lib/misskey-connector"
        cfg = config_from_dict(data, base_dir=Path("/tmp/connector"))
        self.assertEqual(cfg.state_dir, Path("/var/lib/misskey-connector"))

    def test_load_config_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps(VALID), encoding="utf-8")
            cfg = load_config(path)
            self.assertEqual(cfg.state_dir, Path(tmp) / "state")

    def test_youtw_example_loads(self):
        example = (
            Path(__file__).resolve().parent.parent
            / "examples" / "youtw" / "config.json"
        )
        cfg = load_config(example)
        self.assertEqual(cfg.host, "xn--ior.tw")
        self.assertEqual(cfg.username, "ai")
        self.assertEqual(cfg.owner_user_id, "agy61oh08uzl000g")
        self.assertEqual(cfg.http_credential, "custom.misskey-youtw")
        self.assertEqual(cfg.stream_credential, "custom.misskey-youtw-stream")
        self.assertTrue(cfg.direct_reply_owner)
        self.assertEqual(cfg.reply_language, "zh-TW")


class TestConfigInvalid(unittest.TestCase):
    def assert_invalid(self, data):
        with self.assertRaises(ConfigError):
            config_from_dict(data, base_dir=Path("/tmp/connector"))

    def test_missing_host(self):
        data = json.loads(json.dumps(VALID))
        del data["instance"]["host"]
        self.assert_invalid(data)

    def test_host_with_scheme(self):
        data = json.loads(json.dumps(VALID))
        data["instance"]["host"] = "https://misskey.example.com"
        self.assert_invalid(data)

    def test_host_with_port(self):
        data = json.loads(json.dumps(VALID))
        data["instance"]["host"] = "misskey.example.com:443"
        self.assert_invalid(data)

    def test_username_with_at(self):
        data = json.loads(json.dumps(VALID))
        data["account"]["username"] = "@mybot"
        self.assert_invalid(data)

    def test_missing_owner(self):
        data = json.loads(json.dumps(VALID))
        data["owner"] = {}
        self.assert_invalid(data)

    def test_empty_credential(self):
        data = json.loads(json.dumps(VALID))
        data["credentials"]["http"] = ""
        self.assert_invalid(data)

    def test_direct_reply_must_be_bool(self):
        data = json.loads(json.dumps(VALID))
        data["behavior"]["direct_reply_owner"] = "yes"
        self.assert_invalid(data)

    def test_root_must_be_object(self):
        self.assert_invalid(["not", "an", "object"])

    def test_section_must_be_object(self):
        data = json.loads(json.dumps(VALID))
        data["instance"] = "misskey.example.com"
        self.assert_invalid(data)

    def test_missing_file(self):
        with self.assertRaises(ConfigError):
            load_config("/nonexistent/config.json")

    def test_malformed_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(path)


if __name__ == "__main__":
    unittest.main()
