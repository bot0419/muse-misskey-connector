import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from misskey_core import MisskeyClient, build_reply_payload, config_from_dict, reply_visibility


def make_config():
    return config_from_dict(
        {
            "instance": {"host": "misskey.example.com"},
            "account": {"username": "mybot"},
            "owner": {"user_id": "9owner123"},
            "credentials": {"http": "custom.test", "stream": "custom.test-stream"},
        },
        base_dir=Path("/tmp/connector"),
    )


class FakeResponse:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode("utf-8") if payload is not None else b""

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeOpener:
    """Records requests and replays queued JSON responses by endpoint."""

    def __init__(self, responses):
        self.responses = responses  # endpoint suffix -> payload or list
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        url = request.full_url
        for suffix, payload in self.responses.items():
            if url.endswith("/" + suffix):
                if isinstance(payload, list):
                    payload = payload.pop(0)
                return FakeResponse(payload)
        raise AssertionError(f"unexpected request: {url}")


def fake_auth(request, credential_id, host):
    request.add_header("Authorization", f"Bearer fake-for-{credential_id}@{host}")


class TestReplyVisibility(unittest.TestCase):
    def test_public_inherited(self):
        note = {"id": "n1", "visibility": "public", "userId": "u1"}
        self.assertEqual(reply_visibility(note), ("public", None))
        payload = build_reply_payload(note, text="hi")
        self.assertEqual(payload["visibility"], "public")
        self.assertNotIn("visibleUserIds", payload)
        self.assertEqual(payload["replyId"], "n1")
        self.assertEqual(payload["text"], "hi")

    def test_home_inherited(self):
        note = {"id": "n1", "visibility": "home", "userId": "u1"}
        self.assertEqual(reply_visibility(note), ("home", None))

    def test_followers_inherited(self):
        note = {"id": "n1", "visibility": "followers", "userId": "u1"}
        self.assertEqual(reply_visibility(note), ("followers", None))
        payload = build_reply_payload(note, text="hi", cw="cw", file_ids=["f1"])
        self.assertEqual(payload["visibility"], "followers")
        self.assertEqual(payload["cw"], "cw")
        self.assertEqual(payload["fileIds"], ["f1"])

    def test_specified_answers_author_only(self):
        note = {"id": "n1", "visibility": "specified", "userId": "author9"}
        self.assertEqual(reply_visibility(note), ("specified", ["author9"]))
        payload = build_reply_payload(note, text="secret hi")
        self.assertEqual(payload["visibility"], "specified")
        self.assertEqual(payload["visibleUserIds"], ["author9"])

    def test_missing_visibility(self):
        note = {"id": "n1", "userId": "u1"}
        self.assertEqual(reply_visibility(note), (None, None))
        payload = build_reply_payload(note, text="hi")
        self.assertNotIn("visibility", payload)
        self.assertNotIn("visibleUserIds", payload)


class TestClientCalls(unittest.TestCase):
    def test_notes_reply_inherits_visibility_end_to_end(self):
        opener = FakeOpener(
            {
                "notes/show": {"id": "n9", "visibility": "specified", "userId": "author9"},
                "notes/create": {"createdNote": {"id": "n10"}},
            }
        )
        client = MisskeyClient(make_config(), fake_auth, opener=opener)
        result = client.notes_reply("n9", text="reply text")
        self.assertEqual(result, {"createdNote": {"id": "n10"}})
        create_body = json.loads(opener.requests[1].data.decode("utf-8"))
        self.assertEqual(create_body["replyId"], "n9")
        self.assertEqual(create_body["visibility"], "specified")
        self.assertEqual(create_body["visibleUserIds"], ["author9"])
        # Auth provider was applied with the configured credential/host.
        self.assertEqual(
            opener.requests[0].get_header("Authorization"),
            "Bearer fake-for-custom.test@misskey.example.com",
        )

    def test_notes_reply_propagates_show_error(self):
        class ErrorOpener:
            def open(self, request, timeout=None):
                raise urllib.error.HTTPError(
                    request.full_url, 404, "Not Found", {},
                    io.BytesIO(json.dumps({"error": {"code": "NO_SUCH_NOTE"}}).encode()),
                )

        client = MisskeyClient(make_config(), fake_auth, opener=ErrorOpener())
        result = client.notes_reply("missing", text="hi")
        self.assertEqual(result["error"]["status"], 404)

    def test_call_empty_response_is_ok(self):
        opener = FakeOpener({"notes/delete": None})
        client = MisskeyClient(make_config(), fake_auth, opener=opener)
        self.assertEqual(client.notes_delete("n1"), {"ok": True})

    def test_notifications_mark_as_read(self):
        opener = FakeOpener({"i/notifications": {"ok": True}})
        client = MisskeyClient(make_config(), fake_auth, opener=opener)
        client.notifications(limit=5, mark_as_read=True)
        body = json.loads(opener.requests[0].data.decode("utf-8"))
        self.assertEqual(body, {"limit": 5, "markAsRead": True})


if __name__ == "__main__":
    unittest.main()
