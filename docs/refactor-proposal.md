# Refactor proposal: generalize the Misskey connector

Status: implemented 2026-12-10 (phases 1–3 below, plus the test suite
from phase 4; CI and the v1.0.0 release remain). Decisions: Muse-only
generic version, in-place rename to `muse-misskey-connector`, GPL-3.0
license, real 友.tw example config. Production cutover of the 友.tw
deployment to the generic code is a separate, later step.

Implementation notes: the config format is JSON (`config.json`, stdlib
only) rather than the YAML sketched below; the core lives in
`misskey_core/` with the Muse adapter in `bin/` (`muse_adapter.py` plus
thin `misskey.py` / `misskey-stream.py` entry points); guided setup is
`bin/setup.py`. With `examples/youtw/config.json` the refactored code
preserves the original queue/state/status formats, dedupe keys, CLI
surface and outputs.
Goal: let administrators of other Misskey instances use this connector for
their own bot accounts, instead of it being hardwired to 友.tw (xn--ior.tw)
and to Yuna's deployment.

## Current coupling points (audited 2026-12-10)

Instance-specific hardcoding (~15 sites):

- `HOST = "xn--ior.tw"` in `bin/misskey.py` and `bin/misskey-stream.py`.
- Credential IDs `custom.misskey-youtw` / `custom.misskey-youtw-stream`
  referenced in both scripts and `connector.yaml`.
- Absolute paths under `/home/hatch/...` in the systemd unit, the ensure
  script, both hook scripts, and the listener's state directory
  (`workspace/goals/misskey-connection-for-tw/hidden_files`).
- Owner-specific behavior in `CONNECTOR.md` and the events hook prompt:
  direct replies for one specific userId, Yuna's persona wording.

Muse-specific dependencies:

- `dynamic_credentials` surrogate handling (token never touches code).
- Muse hooks as the wake-up mechanism; Muse goals workspace as state home.
- The connector registration format (`connector.yaml`, CONNECTOR.md).

What is already generic: the Misskey API calls, reply visibility
inheritance, streaming event handling, backoff/heartbeat logic, dedupe
design, and the safety rules' structure.

## Proposed architecture

Three layers, so the Misskey logic is written once:

1. **Core** (`misskey_core/`): pure Misskey client — HTTP API wrapper,
   streaming listener, event queue, dedupe. Takes an auth provider
   interface and a config object; knows nothing about Muse or any
   specific instance.
2. **Adapters**:
   - Muse adapter: auth via `dynamic_credentials` surrogates, hooks
     wake the agent, state under the connector's own directory.
   - Standalone adapter (optional, see decisions): auth via environment
     token, listener writes the same JSONL queue, any consumer (cron,
     webhook, another agent framework) can process events.
3. **Configuration** (`config.yaml`, one per deployment):

   ```yaml
   instance:
     host: xn--ior.tw            # any Misskey instance
   account:
     username: ai                # the bot account
   owner:
     user_id: agy61oh08uzl000g   # gets direct replies; others draft-first
   credentials:
     http: custom.misskey-youtw
     stream: custom.misskey-youtw-stream
   paths:
     state_dir: ./state
   behavior:
     direct_reply_owner: true
     reply_language: zh-TW
   ```

## Setup experience for a new instance admin

A guided setup (Muse skill or script) that:

1. Asks for the instance host and bot account.
2. Walks through creating a Misskey API token with the exact scopes
   (`read:account`, `read:notifications`, `write:notes`,
   `write:reactions`, `read:drive`, `write:drive`; optionally
   `read:chat`/`write:chat`).
3. Registers the two Muse credentials (bearer header for HTTP,
   `query_param:i` for streaming) under an instance-derived slug.
4. Generates `config.yaml`, the systemd unit (from a template), and the
   two hook scripts with correct paths.
5. Verifies end to end: `me`, notifications, stream handshake, presence
   `online`, and a test mention round-trip.

## Migration of the current 友.tw deployment

- Keep the running deployment untouched during the refactor.
- Ship `examples/youtw/config.yaml` capturing today's exact settings.
- Cut over by pointing the service and hooks at the generic code with
  that config; verify presence and a test mention; keep the old paths
  until the new ones prove stable for a day.

## Documentation and quality

- README rewritten as a general install guide; 友.tw becomes the worked
  example.
- `CONNECTOR.md` becomes a template with placeholders (instance, bot
  account, owner userId) plus the unchanged safety rules.
- Tests: unit tests for config parsing, reply-visibility logic, and
  event dedupe with a mocked transport; GitHub Actions CI (lint + tests).
- Versioned releases (v1.0.0) once the generic path runs 友.tw in
  production.

## Phases

1. **Parameterize** (no behavior change): config file, templated paths
   and unit; 友.tw runs on generic code with its example config.
   — Done 2026-12-10 in this repo; production cutover pending.
2. **Split core/adapters**: extract `misskey_core`; Muse adapter first,
   standalone adapter if approved.
   — Done 2026-12-10 (Muse adapter only, per decision 1).
3. **Guided setup + docs**: setup flow, general README, connector
   template.
   — Done 2026-12-10 (`bin/setup.py`, README install guide,
   `CONNECTOR.md` template + `examples/youtw/`).
4. **Hardening**: tests, CI, v1.0.0 release, announcement post on 友.tw.
   — Tests done 2026-12-10 (`tests/`, stdlib unittest, no network);
   CI, release and announcement remain.

## Decisions needed from Jim

1. ~~Audience scope~~ — decided 2026-12-10: Muse users only. The
   standalone adapter is dropped; the core/adapter split stays, with the
   Muse adapter as the only adapter (keeps the door open without paying
   for it now).
2. ~~Repository~~ — decided 2026-12-10: rename in place to
   `muse-misskey-connector` (Jim asked for "Muse" in the project name);
   history preserved, GitHub redirects the old URL. The rename itself
   needs Jim's hand in GitHub Settings (the Muse GitHub App has no
   repository-update tool).
3. ~~License~~ — GPL-3.0 (Jim's choice, 2026-12-10, matching
   AIr-Friends). The assistant's MIT recommendation was superseded.
4. ~~Example config~~ — keep the real 友.tw settings as the worked
   example under `examples/youtw/` (accepted 2026-12-10).
