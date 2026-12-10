# Refactor proposal: generalize the Misskey connector

This proposal generalizes the Misskey connector from its 友.tw
deployment to any Misskey instance.

**Status.** Implemented on 2026-12-10. Phases 1 to 3 are complete,
with the test suite from phase 4. CI and the v1.0.0 release remain
open in this record.

**Decisions.** A Muse-only generic version, an in-place rename to
`muse-misskey-connector`, the GPL-3.0 license, and the real 友.tw
example config. Production cutover of the 友.tw deployment to the
generic code is a separate, later step.

**Implementation notes.** The config format is JSON (`config.json`,
stdlib only). The core lives in `misskey_core/`, with the Muse adapter
in `bin/` (`muse_adapter.py` plus thin `misskey.py` and
`misskey-stream.py` entry points). Guided setup is `bin/setup.py`. With
`examples/youtw/config.json`, the refactored code preserves the
original queue, state, and status formats, the dedupe keys, the CLI
surface, and the outputs.

**Goal.** Administrators of other Misskey instances run this connector
for their own bot accounts. The connector currently hardwires 友.tw
(xn--ior.tw) and Yuna's deployment. The refactor removes that coupling.

## Current coupling points (audited 2026-12-10)

Instance-specific hardcoding, about 15 sites.

- `HOST = "xn--ior.tw"` in `bin/misskey.py` and `bin/misskey-stream.py`.
- Credential IDs `custom.misskey-youtw` and
  `custom.misskey-youtw-stream` referenced in both scripts and
  `connector.yaml`.
- Absolute paths under `/home/hatch/...` in the systemd unit,
  `bin/ensure-stream-service.sh`, both hook scripts, and the listener's
  state directory (`workspace/goals/misskey-connection-for-tw/hidden_files`).
- Owner-specific behavior in `CONNECTOR.md` and the events hook prompt.
  Direct replies target one specific userId, and the wording carries
  Yuna's persona.

Muse-specific dependencies.

- `dynamic_credentials` surrogate handling (token never touches code).
- Muse hooks as the wake-up mechanism. Muse goals workspace as state
  home.
- The connector registration format (`connector.yaml`, CONNECTOR.md).

What is already generic. The Misskey API calls, reply visibility
inheritance, streaming event handling, backoff and heartbeat logic, the
dedupe design, and the safety rules' structure.

## Proposed architecture

Three layers keep the Misskey logic in one place.

1. **Core** (`misskey_core/`). A pure Misskey client with an HTTP API
   wrapper, a streaming listener, an event queue, and dedupe. It takes
   an auth provider interface and a config object. It knows nothing
   about Muse or any specific instance.
2. **Adapters**.
   - Muse adapter. Auth through `dynamic_credentials` surrogates, hooks
     wake the agent, state under the connector's own directory.
   - Standalone adapter (optional, see decisions). Auth through an
     environment token. The listener writes the same JSONL queue. Any
     consumer, such as cron, a webhook, or another agent framework,
     can process events.
3. **Configuration** (`config.yaml`, one per deployment).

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

A guided setup, delivered as a Muse skill or script, performs five
steps.

1. Asks for the instance host and bot account.
2. Walks through creating a Misskey API token with the exact scopes
   (`read:account`, `read:notifications`, `write:notes`,
   `write:reactions`, `read:drive`, `write:drive`; optionally
   `read:chat` and `write:chat`).
3. Registers the two Muse credentials (bearer header for HTTP,
   `query_param:i` for streaming) under an instance-derived slug.
4. Generates `config.yaml`, the systemd unit (from a template), and the
   two hook scripts with correct paths.
5. Verifies end to end. The checks cover `me`, notifications, the stream
   handshake, presence `online`, and a test mention round-trip.

## Migration of the current 友.tw deployment

- Keep the running deployment untouched during the refactor.
- Ship `examples/youtw/config.yaml` capturing today's exact settings.
- Cut over by pointing the service and hooks at the generic code with
  that config. Verify presence and a test mention. Keep the old paths
  until the new ones prove stable for a day.

## Documentation and quality

- README rewritten as a general install guide. 友.tw becomes the worked
  example.
- `CONNECTOR.md` becomes a template with placeholders (instance, bot
  account, owner userId) plus the unchanged safety rules.
- Tests. Unit tests cover config parsing, reply-visibility logic, and
  event dedupe with a mocked transport. GitHub Actions CI runs lint
  and tests.
- Versioned releases (v1.0.0) once the generic path runs 友.tw in
  production.

## Phases

1. **Parameterize** (no behavior change). Config file, templated paths
   and unit. 友.tw runs on generic code with its example config. Done
   2026-12-10 in this repo. Production cutover pending.
2. **Split core and adapters.** Extract `misskey_core`. Muse adapter
   first, standalone adapter if approved. Done 2026-12-10, Muse adapter
   only, per decision 1.
3. **Guided setup and docs.** Setup flow, general README, connector
   template. Done 2026-12-10, with `bin/setup.py`, the README install
   guide, and the `CONNECTOR.md` template plus `examples/youtw/`.
4. **Hardening.** Tests, CI, v1.0.0 release, announcement post on 友.tw.
   Tests done 2026-12-10 (`tests/`, stdlib unittest, no network). CI,
   release, and announcement remain.

## Decisions needed from Jim

1. ~~Audience scope~~. Decided 2026-12-10, Muse users only. The
   standalone adapter is dropped. The core and adapter split stays,
   with the Muse adapter as the only adapter. The split keeps the door
   open without paying for it now.
2. ~~Repository~~. Decided 2026-12-10, rename in place to
   `muse-misskey-connector`. Jim asked for "Muse" in the project name.
   History is preserved, and GitHub redirects the old URL. The rename
   itself needs Jim's hand in GitHub Settings. The Muse GitHub App has
   no repository-update tool.
3. ~~License~~. GPL-3.0, Jim's choice on 2026-12-10, matching
   [jim60105/AIr-Friends][air-friends]. The assistant's MIT
   recommendation was superseded.
4. ~~Example config~~. Keep the real 友.tw settings as the worked
   example under `examples/youtw/`. Accepted 2026-12-10.

[air-friends]: https://github.com/jim60105/AIr-Friends
