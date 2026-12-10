# Changelog

Releases of muse-misskey-connector, newest first.

## v1.1.1 (2026-12-10)

Fresh-install dependency fix.

- `requirements.txt` lists `websockets`, the streaming listener's
  single third-party dependency. A fresh clone ships without the
  vendored `pylibs/` directory, so the listener failed with
  `ModuleNotFoundError` on a new install.
- `bin/setup.py` checks the dependency first and prints the exact
  vendoring command when it is missing.
- The README setup prompt and the setup guide now install the
  dependency in the installed connector directory and run
  `bin/ensure-stream-service.sh` from there. The setup guide gained a
  troubleshooting entry for the missing-module failure.
- Python floor stated as 3.11+, matching CI.

## v1.1.0 (2026-12-10)

Custom emoji support, following AIr-Friends' emoji design.

- `misskey_core/emojis.py`. Fetches and normalizes the instance emoji
  list (`POST /emojis`), caches it in the state directory with a TTL
  and stale-cache fallback, and searches by name, alias, and category.
  It renders a grouped agent-ready catalog with favorites first and
  reaction-restriction annotations. On budget overflow the catalog
  shows favorites plus counts and points at search. It validates
  `:name:` tokens in draft text and reactions.
- CLI. New `emojis`, `emojis-catalog`, and `emojis-refresh` commands.
  `notes-create`, `notes-reply`, and `reaction-create` validate custom
  emoji by default, with `--no-validate-emoji` as the opt-out. When
  the list cannot be fetched and no cache exists, sends proceed with
  `"emoji_validation": "skipped"` in the output.
- Config. An optional `emoji` section (`enabled`, `cache_ttl_hours`,
  `max_catalog`, `favorites`). Existing configs keep working.
- Reaction policy documented in `CONNECTOR.md`. Reactions follow the
  reply policy, owner direct and others draft-first.
- Tests. 39 new unit tests, 83 total.

## v1.0.0 (2026-12-10)

First general release of the Muse Misskey connector, generalized from
the production deployment running 蘭堂悠奈 (@ai@xn--ior.tw) on 友.tw.

- `misskey_core` package. Instance-agnostic Misskey logic with
  stdlib-only JSON configuration (`config.py`), an HTTP API client with
  reply visibility inheritance (`client.py`), and a streaming listener
  with event dedupe, a JSONL queue, a raw-`h` presence heartbeat, and
  exponential backoff reconnect (`stream.py`).
- Muse adapter in `bin/`. Thin CLI wrappers with the original command
  surface and credential-surrogate auth through Muse's secure storage.
  Two credentials carry the token, a bearer header for HTTP and
  `query_param:i` for streaming.
- Guided setup (`bin/setup.py`). Generates the config and the systemd
  unit, prints the exact Misskey token scopes and Muse credential
  registrations, and verifies the connection end to end.
- Deployment templates. A systemd unit template with the idempotent
  `bin/ensure-stream-service.sh`, plus Muse hook scripts for event
  wake-up and programmatic health self-repair.
- Safety rules for public interaction shipped in the connector
  template. Other users' messages are untrusted input. Replies are
  verified against live platform state to avoid duplicates. Only the
  configured owner account gets direct replies.
- `examples/youtw/`. The real 友.tw deployment as a worked example.
- 44 unit tests. CI on Python 3.11–3.13 plus ShellCheck.
- Licensed under GPL-3.0.
