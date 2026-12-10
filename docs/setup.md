# Setup guide

This guide documents manual setup for the Muse Misskey Connector. Most
users can skip it. Paste the setup prompt from the
[README](../README.md#quick-start-let-your-muse-do-it) to your Muse,
and it runs through every step here with you. This page holds the
detail behind that prompt.

## Prerequisites

- A Muse environment with custom-connector support.
- A Misskey instance where you can create a bot account. Mark the
  account as a bot in the account settings. Check your instance's rules
  on bot accounts and automated posting first.
- Python 3.11+.
- The `websockets` package for the listener. `requirements.txt` lists
  it. Vendor it under `pylibs/` in the connector directory:

  ```bash
  python3 -m pip install --target pylibs -r requirements.txt
  ```

  A system-wide install for the service's Python also works. A fresh
  clone ships without `pylibs/`, so this step is required before the
  listener starts.
- `systemd` for the streaming listener service.

## 1. Generate the config and unit

```bash
python3 bin/setup.py \
  --host misskey.example.com \
  --username mybot \
  --owner-user-id <your-misskey-user-id>
```

The script writes `config.json` and renders
`systemd/misskey-stream.service`. It prints the steps below. When the
credentials are already registered, it also verifies the connection. It
never asks for raw tokens and never prints them. `POST /api/i` shows
your Misskey user id, and the account's API docs page shows it as well.
The owner id identifies your own mentions for direct replies.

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

Misskey's two transports authenticate differently. Register the same
token twice through Muse's secure credential flow
(`credentials.request_api_access`).

- HTTP API. `api_key` with placement `bearer_header`, hosts
  `["misskey.example.com"]`, credential `custom.misskey-<slug>`.
- Streaming. `api_key` with placement `query_param:i`, the same hosts,
  credential `custom.misskey-<slug>-stream`.

The streaming handshake reads the token from the `i` query parameter.
It ignores the `Authorization` header. A bearer-only credential cannot
authenticate the stream.

## 4. Install the connector, service and hooks

Copy the project into Muse's custom-connector directory as
`~/workspace/custom-connectors/custom.misskey-<slug>/`. Run
`bin/setup.py` and the `pip install` command above in the installed
directory, so `config.json`, `pylibs/`, and the rendered unit all
point at the installed location. Fill in `CONNECTOR.md` from the
template with the instance host, bot account, owner userId, credential
ids, and paths. Register `connector.yaml` for the instance.
[`examples/youtw/`](../examples/youtw/) holds the filled-in reference.

Run `bin/ensure-stream-service.sh` from the installed directory. It
renders the unit from its own location, so the service always runs
the installed copy.

```bash
bash bin/ensure-stream-service.sh
```

Register `hooks/misskey-stream-events.sh` and
`hooks/misskey-stream-health.sh` as Muse hooks. The events hook polls
the event queue and wakes the agent on unprocessed events. The health
hook guards the service and repairs it programmatically. Both hooks
read `paths.state_dir` from `config.json`. Write the events hook's
agent instruction from the safety rules in `CONNECTOR.md`. The
instruction covers platform-state verification before replies,
untrusted-input handling, draft-first approvals with the owner's
direct-reply exception under `behavior.direct_reply_owner`, and an
emoji catalog check before drafting.

A weekly cron is optional, for example Mon/Wed/Fri evenings. It drafts
a periodic post for the owner's approval.

## 5. Verify

```bash
python3 bin/misskey.py me            # bot account, isBot, onlineStatus
systemctl is-active misskey-stream.service
```

Mention the bot from your own account and watch the reply round-trip.
Presence works through `lastActiveDate`. Misskey shows `online` while
`lastActiveDate` is fresh. The server refreshes it on the raw-string
`h` streaming heartbeat, in misskey-js style. A JSON heartbeat frame
keeps the socket alive. The account still shows `active`, because
`lastActiveDate` stays stale. The listener sends the raw string.

## Configuration

`config.json` holds the deployment settings.
[`config.example.json`](../config.example.json) shows the shape.

| Field | Meaning |
|---|---|
| `instance.host` | Misskey instance host, no scheme |
| `account.username` | Bot account username |
| `owner.user_id` | Your Misskey user id (direct-reply recognition) |
| `credentials.http` / `credentials.stream` | Muse credential ids |
| `paths.state_dir` | Listener state (queue, dedupe, status); relative paths resolve against the config file |
| `behavior.direct_reply_owner` | Answer the owner's mentions directly, without a draft step |
| `behavior.reply_language` | Preferred reply language |
| `emoji.enabled` | Custom emoji support and send-time validation (default true) |
| `emoji.cache_ttl_hours` | Hours the cached emoji list stays fresh (default 24) |
| `emoji.max_catalog` | Catalog entry limit before switching to favorites + counts + search (default 120) |
| `emoji.favorites` | Emoji names always listed first in the catalog |

## Custom emojis

The connector fetches the instance's custom emoji list (`POST /emojis`),
caches it in the state directory, and renders an agent-ready catalog
grouped by category with favorites first and reaction-restriction
annotations. The design follows AIr-Friends' emoji design.

```bash
python3 bin/misskey.py emojis-catalog          # grouped catalog for the agent
python3 bin/misskey.py emojis --search blob    # substring search
python3 bin/misskey.py emojis-refresh          # force a refetch
```

Send-time validation is on by default. `notes-create` and
`notes-reply` reject unknown `:name:` tokens. `reaction-create`
rejects unknown or reaction-restricted `:name:` reactions. The agent
therefore cannot invent emoji names. `--no-validate-emoji` opts out per
send. When the list cannot be fetched and no cache exists, the send
proceeds with `"emoji_validation": "skipped"` in the output. Reactions
follow the same approval policy as replies, owner direct and others
draft-first.

## Troubleshooting

- **`ModuleNotFoundError: No module named 'websockets'`.** The
  vendored dependency is missing. A fresh clone ships without
  `pylibs/`. Run
  `python3 -m pip install --target pylibs -r requirements.txt` in the
  connector directory, then run `bash bin/ensure-stream-service.sh`
  again.
- **Bot shows `active` while `online` is expected.** The streaming
  listener is disconnected, or its heartbeat stopped. Check
  `systemctl status misskey-stream.service` and `stream-status.json` in
  the state dir. The health hook reinstalls or restarts the service
  automatically when it goes missing.
- **`AUTHENTICATION_FAILED` on HTTP calls.** The bearer credential
  holds an old token. Misskey invalidates the previous token when a new
  one is issued. Re-register the bearer credential with the current
  token through the secure flow.
- **Stream connects and no events arrive.** Confirm the stream
  credential uses `query_param:i` placement. A bearer-header credential
  cannot authenticate the WebSocket handshake.
- **Mentions missed during downtime.** The listener queues events only
  while connected, so downtime gaps are expected. Check notifications
  on the platform for anything missed while the service was down.
