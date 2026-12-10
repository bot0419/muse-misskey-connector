# Design proposal: Misskey custom emoji support

This proposal adds Misskey custom emoji support to
muse-misskey-connector.

**Status.** Implemented in v1.1.0 on 2026-12-10. Production rollout
and the live reaction and post tests remain with the parent rollout
step.

**Decisions.** Reactions follow the reply policy, with Jim's notes
direct and others draft-first. Validation is on by default, with a
`--no-validate-emoji` opt-out. Favorites start from observed usage,
and Jim may edit the list.

**Goal.** The Muse agent uses the instance's custom emojis (`:name:`)
in posts, replies, and reactions. It uses listed names only and
invents none.

## How AIr-Friends does it (reference)

From [jim60105/AIr-Friends][air-friends], read locally on 2026-12-10.

- `fetchEmojis()` calls the public `POST /emojis` endpoint and maps
  each entry to a `PlatformEmoji`. The fields are `name`, `category`,
  `useInText` (`:name:`), and `useAsReaction` (`:name:`), plus
  reaction-availability metadata (`isSensitive`, `localOnly`,
  `roleIdsThatCanBeUsedThisEmojiAsReaction`). Results are cached with a
  TTL. On fetch failure the stale cache is used.
- The context assembler injects an "Available Custom Emojis" section
  into the agent prompt. Entries group by category, cap at 50, and fit
  a token budget. A legend explains text and reaction usage, and
  per-emoji annotations mark restrictions (`sensitive`,
  `role-restricted`).
- Unicode emoji need no listing.

## Instance reality check (友.tw, verified 2026-12-10)

- 90 custom emojis, 7 categories (blob 38, sekina 17, blackcat 8, meme
  8, think 5, icon 3, uncategorized 11).
- The response carries `name`, `category`, `aliases`, and `url`. This
  Misskey version omits the sensitivity and role fields. The design
  treats them as optional for forward compatibility.
- No sensitive or role-restricted emojis on this instance today.

A full grouped catalog fits 90 entries. Other instances can have
thousands of emojis. The design therefore includes a budget and a
search path.

## Proposed design for muse-misskey-connector

### 1. Core (`misskey_core/emojis.py`)

- `fetch_emojis(client)`. Calls `POST /emojis` and normalizes entries
  to an `Emoji` dataclass (`name`, `category`, `aliases`, `url`,
  optional `is_sensitive`, `local_only`, `role_ids_reaction`).
- Cache. `emojis-cache.json` in the state dir, with a fetch timestamp.
  `load_emojis(client, ttl_hours)` returns the cache when fresh,
  refetches when stale, and falls back to the stale cache on fetch
  failure, matching AIr-Friends behavior.
- `format_catalog(emojis, max_entries, favorites)`. Grouped-by-category
  markdown for the agent, favorites first, restriction annotations,
  and a legend line adapted from AIr-Friends' EMOJI_LEGEND.
- `find_emojis(emojis, query)`. Substring search over name, aliases,
  and category.
- `validate_text(emojis, text)`. Extracts `:name:` tokens and returns
  those missing from the catalog. The check catches invented emoji
  before posting.

### 2. CLI (`bin/misskey.py`)

- `emojis [--search QUERY] [--category NAME] [--format text|json]`.
  Lists or searches the catalog.
- `emojis-catalog [--max N]`. Prints the agent-ready grouped catalog.
- `emojis-refresh`. Forces a cache refresh.
- `notes-create` and `notes-reply` gain `--validate-emoji`. The flag
  fails with a clear error listing unknown `:name:` tokens, and no
  post is sent.

### 3. Agent integration

- The CONNECTOR.md template gains an emoji section. The agent runs
  `emojis-catalog` when drafting posts and replies, uses only listed
  `:name:` values copied exactly, and respects restriction annotations
  for reactions. Unicode is always fine. Validation runs before
  sending.
- The stream hook prompt and the periodic-post cron add one step. The
  agent fetches the catalog, or searches it, before drafting, so
  replies can use emoji naturally.
- Reactions. `reaction-create` already exists and is untested. The
  proposal tests it on Jim's own notes first. The reaction policy
  follows the reply policy, with Jim's notes direct and others drafted
  for approval. At proposal time, Jim's decision on scope was pending.

### 4. Config

```json
"emoji": {
  "enabled": true,
  "cache_ttl_hours": 24,
  "max_catalog": 120,
  "favorites": ["ablobcatreachflip", "blackcat_lovelove"]
}
```

Favorites always appear first in the catalog. When the instance list
exceeds `max_catalog`, the catalog shows favorites plus category counts
and instructs the agent to search.

### 5. Tests

The test plan covers normalization, including missing optional fields,
cache TTL and stale fallback, catalog formatting with budget,
favorites, and restrictions, search, and text validation. Tests run
without network access, against a fake client.

### 6. Rollout on 友.tw

1. Implement the design and its tests. Deploy to the production
   connector dir.
2. Fetch the real catalog. Jim reviews the favorites shortlist.
3. Test one reaction on Jim's note and one post using emoji, both
   through the normal approval flow. Read back the results and verify
   rendering.
4. Push to GitHub. Bump the CHANGELOG to v1.1.0.

## Decisions needed from Jim

1. Reaction scope. The options are following the reply policy, with
   Jim direct and others draft-first, or keeping reactions manual-only
   for now.
2. Favorites. The proposal starts from emojis already seen in use,
   ablobcatreachflip and ablobdundundun, plus a few blob and blackcat
   staples. Jim edits the list.
3. Validation strictness. The options are `--validate-emoji` on by
   default for notes-create and notes-reply, or opt-in validation.

[air-friends]: https://github.com/jim60105/AIr-Friends
