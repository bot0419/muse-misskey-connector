"""Misskey streaming listener (transport-agnostic core).

Maintains a WebSocket to ``wss://<host>/streaming``, subscribes to the
``main`` channel, and appends normalized events to a JSONL queue that a
consumer (in the Muse adapter, a hook/agent pair) drains. Design follows
jim60105/AIr-Friends' Misskey adapter: main-channel subscription, mention
+ chat handling, heartbeat, and exponential-backoff reconnection (base
1s, x2, cap 60s, +-10% jitter).

Authentication is injected:

- ``stream_url_provider`` returns the full streaming URL including the
  ``i`` query parameter (Misskey streaming reads the token from the
  query at handshake time and rejects invalid tokens with HTTP 401).
  It may raise :class:`CredentialUnavailableError` when no credential is
  registered yet; the listener then waits and retries.
- ``identity_fetcher`` returns the bot's own user object (``POST /api/i``)
  or raises; on failure the listener falls back to the identity persisted
  in the state file instead of blocking the stream connection.

The listener only records events. It never replies, never marks
notifications read, and treats event payloads as untrusted public input.

State files (in ``config.state_dir``), unchanged from the original
deployment:

- ``stream-events.jsonl`` — one JSON record per queued event.
- ``stream-state.json`` — seen dedupe keys plus persisted bot identity.
- ``stream-status.json`` — listener state for health checks.
"""

from __future__ import annotations

import asyncio
import json
import random
import signal
import time
from datetime import datetime, timezone
from pathlib import Path

from .config import Config

ACTIONABLE_NOTE_EVENTS = {"mention", "reply", "quote"}
RECORD_ONLY_EVENTS = {"renote", "follow", "followed", "unfollow"}
MAX_SEEN_KEYS = 1000
HEARTBEAT_SECONDS = 60
# misskey-js sends the raw string 'h'; the server treats it as the
# presence heartbeat that refreshes lastActiveDate (online status).
# A JSON {"type": "h"} frame is ignored for presence.
HEARTBEAT_PAYLOAD = "h"
BACKOFF_BASE_MS = 1000
BACKOFF_CAP_MS = 60000
BACKOFF_JITTER = 0.1
CREDENTIAL_RETRY_SECONDS = 60


class CredentialUnavailableError(RuntimeError):
    """The streaming credential is not registered or not usable yet."""


def log(message: str) -> None:
    stamp = datetime.now(timezone.utc).isoformat()
    print(f"[{stamp}] {message}", flush=True)


def backoff_delay(attempt: int, uniform=random.uniform) -> float:
    """Reconnect delay in seconds for a 1-based attempt count.

    Exponential backoff: 1s base, x2 per attempt, 60s cap, +-10% jitter.
    ``attempt`` is the number of consecutive failures so far (the first
    failure is attempt 1, giving a 2s base delay), matching the original
    listener's sequence.
    """
    delay = min(BACKOFF_BASE_MS * (2**attempt), BACKOFF_CAP_MS) / 1000
    delay *= 1 + uniform(-BACKOFF_JITTER, BACKOFF_JITTER)
    return delay


def event_key(event_type: str, body: object) -> str | None:
    """Dedupe key for a main-channel event, or None if not queueable."""
    record = normalize_event(event_type, body, bot_id=None, received_at="")
    return record["key"] if record else None


def normalize_event(
    event_type: str,
    body: object,
    *,
    bot_id: str | None,
    received_at: str,
) -> dict | None:
    """Normalize one main-channel event into a queue record.

    Returns None for events that must not be queued (the bot's own
    notes/messages, malformed payloads, unhandled types). Mention-like
    notifications are normalized through their note so the note-key
    dedupe keeps a single queue entry.
    """
    if event_type in ACTIONABLE_NOTE_EVENTS and isinstance(body, dict):
        note = body
        user = note.get("user") or {}
        if bot_id is not None and note.get("userId") == bot_id:
            return None
        return {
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
    if event_type == "newChatMessage" and isinstance(body, dict):
        if bot_id is not None and body.get("fromUserId") == bot_id:
            return None
        from_user = body.get("fromUser") or {}
        return {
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
    if event_type == "notification" and isinstance(body, dict):
        ntype = body.get("type")
        if ntype in ("mention", "reply", "quote"):
            # The dedicated mention/reply/quote events carry the same
            # note; the note-key dedupe keeps one queue entry.
            note = body.get("note") or {}
            if note.get("id"):
                return normalize_event(
                    ntype, note, bot_id=bot_id, received_at=received_at
                )
            return None
        return {
            "key": f"notification:{body.get('id')}",
            "eventType": f"notification:{ntype}",
            "receivedAt": received_at,
            "notificationId": body.get("id"),
            "userId": body.get("userId"),
            "noteId": (body.get("note") or {}).get("id"),
            "recordOnly": True,
            "createdAt": body.get("createdAt"),
        }
    if event_type in RECORD_ONLY_EVENTS:
        ident = body.get("id") if isinstance(body, dict) else None
        return {
            "key": f"{event_type}:{ident}",
            "eventType": event_type,
            "receivedAt": received_at,
            "recordOnly": True,
        }
    return None


def _atomic_write_json(path: Path, payload: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


class Listener:
    """Streaming listener bound to one connector config."""

    def __init__(
        self,
        config: Config,
        *,
        stream_url_provider,
        identity_fetcher,
        websockets_module=None,
    ) -> None:
        self.config = config
        self.stream_url_provider = stream_url_provider
        self.identity_fetcher = identity_fetcher
        self._websockets = websockets_module
        self.bot_id: str | None = None
        self.bot_username: str | None = None
        self.seen: dict[str, float] = {}
        self.reconnects = 0
        self.last_event_at: str | None = None
        self.stopping = False
        self._load_state()

    # -- state files ----------------------------------------------------

    def _load_state(self) -> None:
        try:
            data = json.loads(self.config.state_file.read_text(encoding="utf-8"))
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
        _atomic_write_json(
            self.config.state_file,
            {
                "seen": self.seen,
                "botId": self.bot_id,
                "botUsername": self.bot_username,
            },
        )

    def _write_status(self, state: str, detail: str = "") -> None:
        _atomic_write_json(
            self.config.status_file,
            {
                "state": state,
                "detail": detail,
                "botUsername": self.bot_username,
                "reconnects": self.reconnects,
                "lastEventAt": self.last_event_at,
                "updatedAt": datetime.now(timezone.utc).isoformat(),
            },
        )

    # -- identity ---------------------------------------------------------

    def _fetch_bot_identity(self) -> None:
        """Resolve the bot's own id/username over the HTTP API.

        Misskey's streaming server ignores api-style messages, so identity
        comes from POST /api/i, the same call AIr-Friends makes before
        connecting its stream. A bad streaming token is rejected at
        handshake with HTTP 401, so a completed handshake plus this
        identity is the auth proof.

        The identity refresh can fail from the service context (egress
        differences), so a failed refresh falls back to the identity
        persisted in the state file instead of blocking the stream
        connection.
        """
        try:
            me = self.identity_fetcher()
            if not isinstance(me, dict) or not me.get("id"):
                raise RuntimeError(f"identity lookup returned no user: {me!r:.120}")
            self.bot_id = me.get("id")
            self.bot_username = me.get("username")
            log(f"bot identity: @{self.bot_username} ({self.bot_id})")
            self._save_state()
        except Exception as exc:  # noqa: BLE001
            log(f"identity refresh failed ({exc}); using persisted identity")
            if not self.bot_id:
                log("no persisted identity yet; self-skip is disabled")

    # -- event queue ------------------------------------------------------

    def _enqueue(self, record: dict) -> None:
        key = record["key"]
        if key in self.seen:
            return
        self.seen[key] = time.time()
        self.last_event_at = record["receivedAt"]
        with self.config.queue_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._save_state()
        log(f"queued {record['eventType']} key={key}")

    def _handle_channel_event(self, event_type: str, body: object) -> None:
        received_at = datetime.now(timezone.utc).isoformat()
        record = normalize_event(
            event_type, body, bot_id=self.bot_id, received_at=received_at
        )
        if record is not None:
            self._enqueue(record)

    # -- websocket session --------------------------------------------------

    def _websockets_lib(self):
        if self._websockets is None:
            import websockets

            self._websockets = websockets
        return self._websockets

    async def _heartbeat(self, ws) -> None:
        while not self.stopping:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            try:
                await ws.send(HEARTBEAT_PAYLOAD)
            except Exception as exc:  # noqa: BLE001
                log(f"heartbeat failed: {exc}")
                return

    async def _session(self) -> None:
        self._fetch_bot_identity()
        url = self.stream_url_provider()
        websockets = self._websockets_lib()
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

    async def run_async(self) -> None:
        self.config.state_dir.mkdir(parents=True, exist_ok=True)
        attempt = 0
        while not self.stopping:
            try:
                await self._session()
                attempt = 0
                if self.stopping:
                    break
                log("session ended; reconnecting")
            except CredentialUnavailableError as exc:
                self._write_status("waiting-for-credential", str(exc))
                log(f"stream credential unavailable: {exc}")
                await asyncio.sleep(CREDENTIAL_RETRY_SECONDS)
                continue
            except Exception as exc:  # noqa: BLE001
                self.reconnects += 1
                attempt += 1
                delay = backoff_delay(attempt)
                self._write_status("reconnecting", f"{type(exc).__name__}: {exc}")
                log(f"session error ({type(exc).__name__}: {exc}); retry in {delay:.1f}s")
                await asyncio.sleep(delay)
        self._write_status("stopped")

    def run(self) -> None:
        """Run the listener until SIGTERM/SIGINT (blocking)."""

        async def _run() -> None:
            task = asyncio.current_task()

            def _stop() -> None:
                self.stopping = True
                if task is not None:
                    task.cancel()

            loop = asyncio.get_running_loop()
            for sig in (signal.SIGTERM, signal.SIGINT):
                loop.add_signal_handler(sig, _stop)
            try:
                await self.run_async()
            except asyncio.CancelledError:
                self._write_status("stopped")
                log("stopped by signal")

        asyncio.run(_run())
