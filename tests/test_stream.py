import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from misskey_core import Listener, backoff_delay, config_from_dict, event_key, normalize_event
from misskey_core.stream import HEARTBEAT_PAYLOAD

BOT_ID = "bot123"
RECEIVED = "2026-12-10T06:00:00+00:00"


def note(note_id="n1", user_id="u1", visibility="public", **extra):
    base = {
        "id": note_id,
        "userId": user_id,
        "user": {"username": "someone", "name": "Some One", "host": None, "isBot": False},
        "visibility": visibility,
        "replyId": None,
        "renoteId": None,
        "cw": None,
        "text": "hello",
        "createdAt": "2026-12-10T05:59:00.000Z",
    }
    base.update(extra)
    return base


class TestEventKeys(unittest.TestCase):
    def test_mention_key(self):
        self.assertEqual(event_key("mention", note("n42")), "note:n42")

    def test_reply_and_quote_share_note_key(self):
        self.assertEqual(event_key("reply", note("n7")), "note:n7")
        self.assertEqual(event_key("quote", note("n7")), "note:n7")

    def test_chat_key(self):
        body = {"id": "m1", "fromUserId": "u2", "fromUser": {}, "text": "hi"}
        self.assertEqual(event_key("newChatMessage", body), "chat:m1")

    def test_notification_key(self):
        body = {"id": "nt1", "type": "reaction", "userId": "u3", "note": {"id": "n1"}}
        self.assertEqual(event_key("notification", body), "notification:nt1")

    def test_mention_notification_collapses_to_note_key(self):
        body = {"id": "nt2", "type": "mention", "userId": "u3", "note": note("n5")}
        self.assertEqual(event_key("notification", body), "note:n5")

    def test_record_only_key(self):
        self.assertEqual(event_key("renote", {"id": "r1"}), "renote:r1")
        self.assertEqual(event_key("follow", {"id": "f1"}), "follow:f1")

    def test_unknown_event_has_no_key(self):
        self.assertIsNone(event_key("somethingElse", {"id": "x"}))


class TestNormalizeEvent(unittest.TestCase):
    def test_mention_record_shape(self):
        record = normalize_event("mention", note(), bot_id=BOT_ID, received_at=RECEIVED)
        self.assertEqual(record["key"], "note:n1")
        self.assertEqual(record["eventType"], "mention")
        self.assertEqual(record["receivedAt"], RECEIVED)
        self.assertEqual(record["noteId"], "n1")
        self.assertEqual(record["userId"], "u1")
        self.assertEqual(record["username"], "someone")
        self.assertFalse(record["isDm"])
        self.assertEqual(record["textPreview"], "hello")

    def test_specified_note_is_dm(self):
        record = normalize_event(
            "mention", note(visibility="specified"), bot_id=BOT_ID, received_at=RECEIVED
        )
        self.assertTrue(record["isDm"])

    def test_own_note_skipped(self):
        record = normalize_event(
            "mention", note(user_id=BOT_ID), bot_id=BOT_ID, received_at=RECEIVED
        )
        self.assertIsNone(record)

    def test_own_chat_message_skipped(self):
        body = {"id": "m1", "fromUserId": BOT_ID, "fromUser": {}, "text": "hi"}
        record = normalize_event("newChatMessage", body, bot_id=BOT_ID, received_at=RECEIVED)
        self.assertIsNone(record)

    def test_record_only_notification(self):
        body = {"id": "nt1", "type": "reaction", "userId": "u3", "note": {"id": "n1"}}
        record = normalize_event("notification", body, bot_id=BOT_ID, received_at=RECEIVED)
        self.assertEqual(record["eventType"], "notification:reaction")
        self.assertTrue(record["recordOnly"])


class TestHeartbeatAndBackoff(unittest.TestCase):
    def test_heartbeat_payload_is_raw_h(self):
        self.assertEqual(HEARTBEAT_PAYLOAD, "h")
        self.assertIsInstance(HEARTBEAT_PAYLOAD, str)

    def test_heartbeat_sends_raw_h(self):
        sent = []

        class FakeWs:
            async def send(self, payload):
                sent.append(payload)

        async def run():
            import misskey_core.stream as stream_module

            original = stream_module.HEARTBEAT_SECONDS
            stream_module.HEARTBEAT_SECONDS = 0.01
            try:
                listener = make_listener(Path(tempfile.mkdtemp()))
                task = asyncio.create_task(listener._heartbeat(FakeWs()))
                await asyncio.sleep(0.05)
                listener.stopping = True
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
            finally:
                stream_module.HEARTBEAT_SECONDS = original

        asyncio.run(run())
        self.assertTrue(sent)
        self.assertTrue(all(payload == "h" for payload in sent))

    def test_backoff_sequence_no_jitter(self):
        zero = lambda a, b: 0.0  # noqa: E731
        self.assertEqual(backoff_delay(1, uniform=zero), 2.0)
        self.assertEqual(backoff_delay(2, uniform=zero), 4.0)
        self.assertEqual(backoff_delay(3, uniform=zero), 8.0)
        self.assertEqual(backoff_delay(5, uniform=zero), 32.0)
        self.assertEqual(backoff_delay(6, uniform=zero), 60.0)  # capped
        self.assertEqual(backoff_delay(20, uniform=zero), 60.0)

    def test_backoff_jitter_bounds(self):
        low = backoff_delay(3, uniform=lambda a, b: a)
        high = backoff_delay(3, uniform=lambda a, b: b)
        self.assertAlmostEqual(low, 8.0 * 0.9)
        self.assertAlmostEqual(high, 8.0 * 1.1)


def make_listener(state_dir: Path) -> Listener:
    cfg = config_from_dict(
        {
            "instance": {"host": "misskey.example.com"},
            "account": {"username": "mybot"},
            "owner": {"user_id": "9owner123"},
            "paths": {"state_dir": str(state_dir)},
        },
        base_dir=state_dir,
    )
    listener = Listener(
        cfg,
        stream_url_provider=lambda: "wss://misskey.example.com/streaming?i=fake",
        identity_fetcher=lambda: {"id": BOT_ID, "username": "mybot"},
        websockets_module=object(),
    )
    listener.bot_id = BOT_ID
    listener.bot_username = "mybot"
    return listener


class TestListenerQueue(unittest.TestCase):
    def test_enqueue_dedupes_by_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            listener = make_listener(state_dir)
            listener._handle_channel_event("mention", note("n1"))
            listener._handle_channel_event("mention", note("n1"))  # duplicate
            listener._handle_channel_event("reply", note("n1"))  # same note key
            lines = (state_dir / "stream-events.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            record = json.loads(lines[0])
            self.assertEqual(record["key"], "note:n1")
            self.assertEqual(record["eventType"], "mention")

    def test_state_and_status_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            listener = make_listener(state_dir)
            listener._handle_channel_event("mention", note("n2"))
            state = json.loads((state_dir / "stream-state.json").read_text(encoding="utf-8"))
            self.assertIn("note:n2", state["seen"])
            self.assertEqual(state["botId"], BOT_ID)
            listener._write_status("connected")
            status = json.loads((state_dir / "stream-status.json").read_text(encoding="utf-8"))
            self.assertEqual(status["state"], "connected")
            self.assertEqual(status["botUsername"], "mybot")
            self.assertIn("updatedAt", status)
            self.assertIn("lastEventAt", status)
            self.assertIn("reconnects", status)

    def test_identity_fallback_to_persisted(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            (state_dir / "stream-state.json").write_text(
                json.dumps({"seen": {}, "botId": "persisted1", "botUsername": "mybot"}),
                encoding="utf-8",
            )
            cfg = config_from_dict(
                {
                    "instance": {"host": "misskey.example.com"},
                    "account": {"username": "mybot"},
                    "owner": {"user_id": "9owner123"},
                    "paths": {"state_dir": str(state_dir)},
                },
                base_dir=state_dir,
            )

            def failing_fetcher():
                raise RuntimeError("egress blocked")

            listener = Listener(
                cfg,
                stream_url_provider=lambda: "wss://example.invalid/streaming?i=fake",
                identity_fetcher=failing_fetcher,
                websockets_module=object(),
            )
            listener._fetch_bot_identity()
            self.assertEqual(listener.bot_id, "persisted1")


if __name__ == "__main__":
    unittest.main()
