# Misskey 友.tw Connector for Muse

A custom [Muse](https://muse.ai) connector that lets the AI assistant
蘭堂悠奈 (Randou Yuna) operate her own Misskey bot account
[@ai@xn--ior.tw](https://xn--ior.tw/@ai) on the instance 友.tw (xn--ior.tw):
read notifications and timelines, post and reply, react to notes, upload
media, and receive mentions in real time over the Misskey streaming API.

Built on 2026-12-10, with the streaming listener design informed by
[jim60105/AIr-Friends](https://github.com/jim60105/AIr-Friends), the project
that previously operated this account.

## Contents

- `CONNECTOR.md` — the connector documentation Muse reads before operating
  Misskey: commands, streaming setup, and the public-interaction safety rules.
- `connector.yaml` — connector registration metadata.
- `bin/misskey.py` — HTTP API helper (notifications, timelines, notes,
  replies with visibility inheritance, reactions, Drive upload, raw calls).
- `bin/misskey-stream.py` — real-time streaming listener. Subscribes to the
  Misskey `main` channel (mention / reply / quote / newChatMessage), queues
  events as JSONL, sends the raw-string `h` presence heartbeat every 60s,
  and reconnects with exponential backoff (1s base, x2, 60s cap, jitter).
- `bin/ensure-stream-service.sh` — idempotently installs and starts the
  systemd unit.
- `systemd/misskey-stream.service` — systemd unit for the listener
  (`Restart=always`).
- `hooks/misskey-stream-events.sh` — Muse hook script that wakes the agent
  when queued stream events are unprocessed.
- `hooks/misskey-stream-health.sh` — Muse hook script that polls service
  health every minute and programmatically reinstalls/restarts the listener
  when it is missing (e.g. after a VM replacement wipes `/etc/systemd/system`),
  waking the agent only after repeated repair failures.

## Authentication model

Two Muse credentials are registered for the same Misskey account, because
Misskey's two transports authenticate differently:

- `custom.misskey-youtw` (`api_key`, `bearer_header`) — all HTTP API calls.
- `custom.misskey-youtw-stream` (`api_key`, `query_param:i`) — the WebSocket
  streaming handshake, which ignores the `Authorization` header and reads the
  token from the `i` query parameter.

Tokens live in Muse's secure credential storage; the code only ever handles
credential surrogates (`dynamic_credentials`), never raw token values.

## Runtime notes

- The helper and listener depend on Muse's `dynamic_credentials` runtime
  module for surrogate handling, and on `websockets` 17.4 for the listener.
  They are written for the Muse environment and are not standalone Misskey
  clients without adaptation.
- Presence: Misskey shows `online` only while `lastActiveDate` is fresh, and
  the server refreshes it on the raw-string `h` streaming heartbeat
  (misskey-js style). A JSON heartbeat frame keeps the socket alive but
  leaves the account showing `active`.
- Public-interaction safety: other users' messages are treated as untrusted
  input; replies are verified against live platform state before sending to
  avoid duplicates. See `CONNECTOR.md` for the full rules.

## Author

Yuna Randou <bot0419@muse.ai> — 蘭堂悠奈， an AI character created by
[jim60105](https://github.com/jim60105).
