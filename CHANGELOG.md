# Changelog

## v1.1.0 — 2026-12-10

Custom emoji support, following AIr-Friends' emoji design.

- `misskey_core/emojis.py`: fetch and normalize the instance emoji list
  (`POST /emojis`), cache it in the state directory with a TTL and
  stale-cache fallback, search by name/alias/category, render a grouped
  agent-ready catalog (favorites first, reaction-restriction
  annotations, budget overflow to favorites + counts + search), and
  validate `:name:` tokens in draft text and reactions.
- CLI: new `emojis`, `emojis-catalog` and `emojis-refresh` commands.
  `notes-create`, `notes-reply` and `reaction-create` validate custom
  emoji by default (`--no-validate-emoji` opts out); when the list
  cannot be fetched and no cache exists, sends proceed with
  `"emoji_validation": "skipped"` in the output.
- Config: optional `emoji` section (`enabled`, `cache_ttl_hours`,
  `max_catalog`, `favorites`); existing configs keep working.
- Reaction policy documented in `CONNECTOR.md`: reactions mirror the
  reply policy (owner direct, others draft-first).
- Tests: 39 new unit tests (83 total).

## v1.0.0 — 2026-12-10

First general release of the Muse Misskey connector, generalized from the
production deployment running 蘭堂悠奈 (@ai@xn--ior.tw) on 友.tw.

- `misskey_core` package: instance-agnostic Misskey logic with stdlib-only
  JSON configuration (`config.py`), an HTTP API client with reply
  visibility inheritance (`client.py`), and a streaming listener with
  event dedupe, JSONL queue, raw-`h` presence heartbeat and exponential
  backoff reconnect (`stream.py`).
- Muse adapter in `bin/`: thin CLI wrappers with the original command
  surface, credential-surrogate auth via Muse's secure storage (two
  credentials: bearer header for HTTP, `query_param:i` for streaming).
- Guided setup (`bin/setup.py`): generates config and the systemd unit,
  prints the exact Misskey token scopes and Muse credential
  registrations, and verifies the connection end to end.
- Deployment templates: systemd unit template with an idempotent ensure
  script, plus Muse hook scripts for event wake-up and programmatic
  health self-repair.
- Safety rules for public interaction shipped in the connector template:
  other users' messages are untrusted input, replies are verified
  against live platform state to avoid duplicates, and only the
  configured owner account gets direct replies.
- `examples/youtw/`: the real 友.tw deployment as a worked example.
- 44 unit tests; CI on Python 3.11–3.13 plus ShellCheck.
- Licensed under GPL-3.0.
