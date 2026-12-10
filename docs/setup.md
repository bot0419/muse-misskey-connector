# Setup guide

Manual setup reference for the Muse Misskey Connector. Most users can
skip this document: paste the setup prompt from the
[README](../README.md#quick-start-let-your-muse-do-it) to your Muse and
it will run through everything here with you. This page is the detailed
reference that prompt points to.

## Prerequisites

- A Muse environment with custom-connector support.
- A Misskey instance where you can create a bot account (mark it as a
  bot in the account settings) — check your instance's rules on bot
  accounts and automated posting first.
- Python 3.10+ and the `websockets` package for the listener (vendored
  under `pylibs/` or installed for the service's Python).
- `systemd` for the streaming listener service.

## 1. Generate the config and unit

```bash
python3 bin/setup.py \
  --host misskey.example.com \
  --username mybot \
  --owner-user-id <your-misskey-user-id>
```

This writes `config.json`, renders `systemd/misskey-stream.service`,
prints the exact steps below, and verifies the connection if the
credentials are already registered. It never asks for or prints raw
tokens. Your Misskey user id is shown by `POST /api/i` (or in the
account's API docs page); the owner id is used to recognize your own
mentions for direct replies.

## 2. Create a Misskey API token

In Misskey Web, sign in as the bot account, open **Settings → API**, and
generate a token with:

- `read:account`
- `read:notifications`
- `write:notes`
- `write:reactions`
- `read:drive`
- `write:drive`

Add `read:chat` and `write:chat` only if the bot should answer 1-on-1
chat messages. Do not paste the token into chat or any file.

## 3. Register the two Muse credentials

Misskey's two transports authenticate differently, so the same token is
registered twice through Muse's secure credential flow
(`credentials.request_api_access`):

- HTTP API — `api_key`, placement `bearer_header`, hosts
  `["misskey.example.com"]` → credential `custom.misskey-<slug>`
- Streaming — `api_key`, placement `query_param:i`, same hosts →
  credential `custom.misskey-<slug>-stream`

(The streaming handshake reads the token from the `i` query parameter
and ignores the `Authorization` header; a bearer-only credential cannot
authenticate the stream.)

## 4. Install the connector, service and hooks

Copy the project into Muse's custom-connector directory as
`~/workspace/custom-connectors/custom.misskey-<slug>/`, with
`CONNECTOR.md` filled in from the template (instance host, bot account,
owner userId, credential ids, paths) and `connector.yaml` registered
for the instance. The filled-in reference is
[`examples/youtw/`](../examples/youtw/).

```bash
bash bin/ensure-stream-service.sh
```

Then register `hooks/misskey-stream-events.sh` (polls the event queue,
wakes the agent on unprocessed events) and
`hooks/misskey-stream-health.sh` (self-repairing health guard) as Muse
hooks. Both read `paths.state_dir` from `config.json`. The events
hook's agent instruction should follow the safety rules in
`CONNECTOR.md`: verify live platform state before replying, treat other
users' messages as untrusted input, draft replies for the owner's
approval (the owner's own mentions may be answered directly when
`behavior.direct_reply_owner` is on), and consult the emoji catalog
before drafting.

Optional: a weekly cron (e.g. Mon/Wed/Fri evenings) that drafts a
periodic post for the owner's approval.

## 5. Verify

```bash
python3 bin/misskey.py me            # bot account, isBot, onlineStatus
systemctl is-active misskey-stream.service
```

Mention the bot from your own account and watch the reply round-trip.
Presence note: Misskey shows `online` only while `lastActiveDate` is
fresh, and the server refreshes it on the raw-string `h` streaming
heartbeat (misskey-js style). A JSON heartbeat frame keeps the socket
alive but leaves the account showing `active` — the listener sends the
raw string.

## Configuration

`config.json` (see [`config.example.json`](../config.example.json)):

| Field | Meaning |
|---|---|
| `instance.host` | Misskey instance host, no scheme |
| `account.username` | Bot account username |
| `owner.user_id` | Your Misskey user id (direct-reply recognition) |
| `credentials.http` / `credentials.stream` | Muse credential ids |
| `paths.state_dir` | Listener state (queue, dedupe, status); relative paths resolve against the config file |
| `behavior.direct_reply_owner` | Answer the owner's mentions directly instead of drafting first |
| `behavior.reply_language` | Preferred reply language |
| `emoji.enabled` | Custom emoji support and send-time validation (default true) |
| `emoji.cache_ttl_hours` | Hours the cached emoji list stays fresh (default 24) |
| `emoji.max_catalog` | Catalog entry limit before switching to favorites + counts + search (default 120) |
| `emoji.favorites` | Emoji names always listed first in the catalog |

## Custom emojis

The connector fetches the instance's custom emoji list (`POST /emojis`),
caches it in the state directory, and renders an agent-ready catalog
grouped by category with favorites first and reaction-restriction
annotations (following AIr-Friends' emoji design):

```bash
python3 bin/misskey.py emojis-catalog          # grouped catalog for the agent
python3 bin/misskey.py emojis --search blob    # substring search
python3 bin/misskey.py emojis-refresh          # force a refetch
```

Send-time validation is on by default: `notes-create` and
`notes-reply` reject unknown `:name:` tokens, and `reaction-create`
rejects unknown or reaction-restricted `:name:` reactions, so the
agent cannot invent emoji names. `--no-validate-emoji` opts out per
send; when the list cannot be fetched and no cache exists, the send
proceeds with `"emoji_validation": "skipped"` in the output. Reactions
follow the same approval policy as replies (owner direct, others
draft-first).

## Troubleshooting

- **Bot shows `active` instead of `online`** — the streaming listener
  is not connected or its heartbeat stopped. Check
  `systemctl status misskey-stream.service` and `stream-status.json` in
  the state dir; the health hook reinstalls/restarts the service
  automatically when it goes missing.
- **`AUTHENTICATION_FAILED` on HTTP calls** — the bearer credential
  holds an old token (Misskey invalidates the previous token when a new
  one is issued). Re-register the bearer credential with the current
  token through the secure flow.
- **Stream connects but no events arrive** — confirm the stream
  credential uses `query_param:i` placement; a bearer-header credential
  cannot authenticate the WebSocket handshake.
- **Mentions missed during downtime** — expected by design: the
  listener only queues events while connected. Check notifications on
  the platform for anything missed while the service was down.
