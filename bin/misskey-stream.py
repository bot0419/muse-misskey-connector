#!/usr/bin/env python3
"""Misskey streaming listener for 悠奈 (@ai@xn--ior.tw).

Maintains a WebSocket to wss://xn--ior.tw/streaming, subscribes to the
`main` channel, and appends normalized events to a JSONL queue that the
Muse hook/agent drains. Design follows jim60105/AIr-Friends' Misskey
adapter: main-channel subscription, mention + chat handling, heartbeat,
and exponential-backoff reconnection (base 1s, x2, cap 60s, +-10% jitter).

Authentication: Misskey streaming reads the token from the `i` query
parameter at handshake time, so this listener uses the dedicated
`custom.misskey-youtw-stream` credential (query_param placement). Only
the hsurr: surrogate is handled here; Muse swaps in the real token on
the approved egress request. The surrogate is never logged.

The listener only records events. It never replies, never marks
notifications read, and treats event payloads as untrusted public input.
Whether @ai has already replied is verified by the agent against live
platform state before any reply is drafted.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

CONNECTOR_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CONNECTOR_DIR / "pylibs"))
sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")

from dynamic_credentials import DynamicCredentialError, dynamic_credential_entry  # noqa: E402
import websockets  # noqa: E402

HOST = "xn--ior.tw"
STREAM_CREDENTIAL = "custom.misskey-youtw-stream"
STATE_DIR = Path(
    os.environ.get(
        "MISSKEY_STREAM_STATE_DIR",
        "/home/hatch/workspace/goals/misskey-connection-for-tw/hidden_files",
    )
)
QUEUE_FILE = STATE_DIR / "stream-events.jsonl"
STATE_FILE = STATE_DIR / "stream-state.json"
STATUS_FILE = STATE_DIR / "stream-status.json"

ACTIONABLE_NOTE_EVENTS = {"mention", "reply", "quote"}
RECORD_ONLY_EVENTS = {"renote", "follow", "followed", "unfollow"}
MAX_SEEN_KEYS = 1000
HEARTBEAT_SECONDS = 60


def log(message: str) -> None:
    stamp = datetime.now(timezone.utc).isoformat()
    print(f"[{stamp}] {message}", flush=True)


def ensure_proxy_env() -> None:
    """Make the egress proxy and CA settings visible to the WS client.

    Tool processes inherit these from their environment, but systemd
    services start with a minimal environment. The runtime publishes
    them in /etc/environment; read that file at startup instead of
    storing values in the unit file.
    """
    if os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY"):
        return
    wanted = {
        "http_proxy", "https_proxy", "all_proxy", "no_proxy",
        "ssl_cert_file", "ssl_cert_dir", "requests_ca_bundle",
        "curl_ca_bundle", "aws_ca_bundle", "node_extra_ca_certs",
        "git_ssl_cainfo",
    }
    try:
        for line in Path("/etc/environment").read_text(encoding="utf-8").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and key.lower() in wanted:
                os.environ.setdefault(key, value.strip().strip('"'))
    except OSError as exc:
        log(f"proxy discovery failed: {exc}")


def atomic_write_json(path: Path, payload: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


class Listener:
    def __init__(self) -> None:
        self.bot_id: str | None = None
        self.bot_username: str | None = None
        self.seen: dict[str, float] = {}
        self.reconnects = 0
        self.last_event_at: str | None = None
        self.stopping = False
        self._load_state()

    def _load_state(self) -> None:
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            seen = data.get("seen", {})
            if isinstance(seen, dict):
                self.seen = {str(k): float(v) for k, v in seen.items()}
            self.bot_id = data.get("botId") or None
            self.bot_username = data.get("botUsername") or None
        except (OSError, ValueError):
            self.seen = {}

    def _save_state(self) -> None:
        if len(self.seen) > MAX_SEEN_KEYS:
            newest = sorted(self.seen.items(), key=lambda kv: kv[1])[-MAX_SEEN_KEYS:]
            self.seen = dict(newest)
        atomic_write_json(
            STATE_FILE,
            {
                "seen": self.seen,
                "botId": self.bot_id,
                "botUsername": self.bot_username,
            },
        )

    def _write_status(self, state: str, detail: str = "") -> None:
        atomic_write_json(
            STATUS_FILE,
            {
                "state": state,
                "detail": detail,
                "botUsername": self.bot_username,
                "reconnects": self.reconnects,
                "lastEventAt": self.last_event_at,
                "updatedAt": datetime.now(timezone.utc).isoformat(),
            },
        )

    def _stream_url(self) -> str:
        entry = dynamic_credential_entry(STREAM_CREDENTIAL)
        surrogate = str(entry["surrogate"]).strip()
        return f"wss://{HOST}/streaming?i={surrogate}"

    def _fetch_bot_identity(self) -> None:
        """Resolve the bot's own id/username over the HTTP API.

        Misskey's streaming server ignores api-style messages, so identity
        comes from POST /api/i with the bearer credential, the same call
        AIr-Friends makes before connecting its stream. A bad streaming
        token is rejected at handshake with HTTP 401, so a completed
        handshake plus this identity is the auth proof.

        The bearer surrogate swap depends on the egress path and can fail
        from the service context, so a failed refresh falls back to the
        identity persisted in the state file instead of blocking the
        stream connection.
        """
        import urllib.request

        from dynamic_credentials import add_surrogate_to_request

        try:
            request = urllib.request.Request(
                f"https://{HOST}/api/i",
                data=b"{}",
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            add_surrogate_to_request(
                request, "custom.misskey-youtw", allowed_hosts=[HOST]
            )
            with urllib.request.urlopen(request, timeout=20) as response:
                me = json.loads(response.read().decode("utf-8"))
            self.bot_id = me.get("id")
            self.bot_username = me.get("username")
            log(f"bot identity: @{self.bot_username} ({self.bot_id})")
            self._save_state()
        except Exception as exc:  # noqa: BLE001
            log(f"identity refresh failed ({exc}); using persisted identity")
            if not self.bot_id:
                log("no persisted identity yet; self-skip is disabled")

    def _enqueue(self, record: dict) -> None:
        key = record["key"]
        if key in self.seen:
            return
        self.seen[key] = time.time()
        self.last_event_at = record["receivedAt"]
        with QUEUE_FILE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._save_state()
        log(f"queued {record['eventType']} key={key}")

    def _handle_channel_event(self, event_type: str, body: object) -> None:
        received_at = datetime.now(timezone.utc).isoformat()
        if event_type in ACTIONABLE_NOTE_EVENTS and isinstance(body, dict):
            note = body
            user = note.get("user") or {}
            if note.get("userId") == self.bot_id:
                return
            self._enqueue(
                {
                    "key": f"note:{note.get('id')}",
                    "eventType": event_type,
                    "receivedAt": received_at,
                    "noteId": note.get("id"),
                    "userId": note.get("userId"),
                    "username": user.get("username"),
                    "displayName": user.get("name"),
                    "userHost": user.get("host"),
                    "isBot": bool(user.get("isBot")),
                    "visibility": note.get("visibility"),
                    "isDm": note.get("visibility") == "specified",
                    "replyId": note.get("replyId"),
                    "renoteId": note.get("renoteId"),
                    "cw": note.get("cw"),
                    "textPreview": (note.get("text") or "")[:500],
                    "createdAt": note.get("createdAt"),
                }
            )
        elif event_type == "newChatMessage" and isinstance(body, dict):
            if body.get("fromUserId") == self.bot_id:
                return
            from_user = body.get("fromUser") or {}
            self._enqueue(
                {
                    "key": f"chat:{body.get('id')}",
                    "eventType": event_type,
                    "receivedAt": received_at,
                    "messageId": body.get("id"),
                    "userId": body.get("fromUserId"),
                    "username": from_user.get("username"),
                    "displayName": from_user.get("name"),
                    "isBot": bool(from_user.get("isBot")),
                    "isDm": True,
                    "textPreview": (body.get("text") or "")[:500],
                    "createdAt": body.get("createdAt"),
                }
            )
        elif event_type == "notification" and isinstance(body, dict):
            ntype = body.get("type")
            if ntype in ("mention", "reply", "quote"):
                # The dedicated mention/reply/quote events carry the same
                # note; the note-key dedupe keeps one queue entry.
                note = body.get("note") or {}
                if note.get("id"):
                    self._handle_channel_event(ntype, note)
                return
            self._enqueue(
                {
                    "key": f"notification:{body.get('id')}",
                    "eventType": f"notification:{ntype}",
                    "receivedAt": received_at,
                    "notificationId": body.get("id"),
                    "userId": body.get("userId"),
                    "noteId": (body.get("note") or {}).get("id"),
                    "recordOnly": True,
                    "createdAt": body.get("createdAt"),
                }
            )
        elif event_type in RECORD_ONLY_EVENTS:
            ident = body.get("id") if isinstance(body, dict) else None
            self._enqueue(
                {
                    "key": f"{event_type}:{ident}",
                    "eventType": event_type,
                    "receivedAt": received_at,
                    "recordOnly": True,
                }
            )

    async def _heartbeat(self, ws) -> None:
        while not self.stopping:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            try:
                # misskey-js sends the raw string 'h'; the server treats it as
                # the presence heartbeat that refreshes lastActiveDate (online
                # status). A JSON {"type": "h"} frame is ignored for presence.
                await ws.send("h")
            except Exception as exc:  # noqa: BLE001
                log(f"heartbeat failed: {exc}")
                return

    async def _session(self) -> None:
        self._fetch_bot_identity()
        url = self._stream_url()
        async with websockets.connect(
            url,
            open_timeout=20,
            ping_interval=30,
            ping_timeout=20,
            close_timeout=10,
            max_size=4 * 1024 * 1024,
        ) as ws:
            # A completed handshake means the token was accepted; Misskey
            # rejects an invalid streaming token with HTTP 401.
            log(f"websocket open; authenticated as @{self.bot_username}")
            await ws.send(
                json.dumps(
                    {"type": "connect", "body": {"channel": "main", "id": "main1"}}
                )
            )
            self._write_status("connected")
            heartbeat_task = asyncio.create_task(self._heartbeat(ws))
            try:
                while not self.stopping:
                    # No recv deadline: a quiet main channel is normal, and
                    # the ping/pong cycle detects dead connections.
                    raw = await ws.recv()
                    try:
                        data = json.loads(raw)
                    except ValueError:
                        continue
                    if data.get("type") == "channel":
                        body = data.get("body") or {}
                        if body.get("id") == "main1":
                            self._handle_channel_event(
                                str(body.get("type")), body.get("body")
                            )
            finally:
                heartbeat_task.cancel()

    async def run(self) -> None:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        attempt = 0
        while not self.stopping:
            try:
                await self._session()
                attempt = 0
                if self.stopping:
                    break
                log("session ended; reconnecting")
            except DynamicCredentialError as exc:
                self._write_status("waiting-for-credential", str(exc))
                log(f"stream credential unavailable: {exc}")
                await asyncio.sleep(60)
                continue
            except Exception as exc:  # noqa: BLE001
                self.reconnects += 1
                attempt += 1
                delay = min(1000 * (2**attempt), 60000) / 1000
                delay *= 1 + random.uniform(-0.1, 0.1)
                self._write_status("reconnecting", f"{type(exc).__name__}: {exc}")
                log(f"session error ({type(exc).__name__}: {exc}); retry in {delay:.1f}s")
                await asyncio.sleep(delay)
        self._write_status("stopped")


def main() -> None:
    ensure_proxy_env()
    listener = Listener()

    async def _run() -> None:
        task = asyncio.current_task()

        def _stop() -> None:
            listener.stopping = True
            if task is not None:
                task.cancel()

        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, _stop)
        try:
            await listener.run()
        except asyncio.CancelledError:
            listener._write_status("stopped")
            log("stopped by signal")

    asyncio.run(_run())


if __name__ == "__main__":
    main()
