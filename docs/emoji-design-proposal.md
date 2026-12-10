# Design proposal: Misskey custom emoji support

Status: implemented in v1.1.0 (2026-12-10); production rollout and the
live reaction/post tests remain with the parent rollout step. Decisions: reactions
follow the reply policy (Jim's notes: direct; others: draft-first);
validation on by default with a `--no-validate-emoji` opt-out;
favorites seeded from observed usage, Jim may edit the list.
Goal: let the Muse agent use the instance's custom emojis (`:name:`) in
posts, replies, and reactions — correctly, and without inventing names.

## How AIr-Friends does it (reference)

From jim60105/AIr-Friends (read locally, 2026-12-10):

- `fetchEmojis()` calls the public `POST /emojis` endpoint and maps each
  entry to a `PlatformEmoji`: `name`, `category`, `useInText` (`:name:`),
  `useAsReaction` (`:name:`), plus reaction-availability metadata
  (`isSensitive`, `localOnly`, `roleIdsThatCanBeUsedThisEmojiAsReaction`).
  Results are cached with a TTL; on fetch failure the stale cache is used.
- The context assembler injects an "Available Custom Emojis" section into
  the agent prompt: grouped by category, capped at 50 entries, fitted to
  a token budget, with a legend explaining text vs. reaction usage and
  per-emoji restriction annotations (`sensitive`, `role-restricted`).
- Unicode emoji need no listing.

## Instance reality check (友.tw, verified 2026-12-10)

- 90 custom emojis, 7 categories (blob 38, sekina 17, blackcat 8, meme 8,
  think 5, icon 3, uncategorized 11).
- Response fields: `name`, `category`, `aliases`, `url` (this Misskey
  version does not return the sensitivity/role fields; treat them as
  optional for forward compatibility).
- No sensitive or role-restricted emojis on this instance today.

90 entries fit a full grouped catalog; other instances can have
thousands, so the design needs a budget + search path.

## Proposed design for muse-misskey-connector

### 1. Core (`misskey_core/emojis.py`)

- `fetch_emojis(client)`: `POST /emojis`, normalize to an `Emoji`
  dataclass (`name`, `category`, `aliases`, `url`, optional
  `is_sensitive`, `local_only`, `role_ids_reaction`).
- Cache: `emojis-cache.json` in the state dir with fetch timestamp;
  `load_emojis(client, ttl_hours)` returns cache when fresh, refetches
  when stale, falls back to stale cache on fetch failure (AIr-Friends
  behavior).
- `format_catalog(emojis, max_entries, favorites)`: grouped-by-category
  markdown for the agent, favorites first, restriction annotations,
  legend line (adapted from AIr-Friends' EMOJI_LEGEND).
- `find_emojis(emojis, query)`: substring search over name + aliases +
  category.
- `validate_text(emojis, text)`: extract `:name:` tokens, return those
  not in the catalog (catches invented emoji before posting).

### 2. CLI (`bin/misskey.py`)

- `emojis [--search QUERY] [--category NAME] [--format text|json]`:
  list/search the catalog.
- `emojis-catalog [--max N]`: print the agent-ready grouped catalog.
- `emojis-refresh`: force cache refresh.
- `notes-create` / `notes-reply` gain `--validate-emoji`: fail with a
  clear error listing unknown `:name:` tokens (no post sent).

### 3. Agent integration

- CONNECTOR.md template gains an emoji section: run `emojis-catalog`
  when drafting posts/replies, use only listed `:name:` values copied
  exactly, respect restriction annotations for reactions, unicode is
  always fine, validate before sending.
- Stream hook prompt and the periodic-post cron add one step: fetch the
  catalog (or search it) before drafting, so replies can use emoji
  naturally.
- Reactions: `reaction-create` already exists but is untested. Proposal:
  test it on Jim's own notes first; reaction policy mirrors reply
  policy (Jim's notes: direct; others: draft for approval) — pending
  Jim's decision.

### 4. Config

```json
"emoji": {
  "enabled": true,
  "cache_ttl_hours": 24,
  "max_catalog": 120,
  "favorites": ["ablobcatreachflip", "blackcat_lovelove"]
}
```

Favorites always appear first in the catalog; when the instance list
exceeds `max_catalog`, the catalog shows favorites plus category counts
and instructs the agent to search.

### 5. Tests

Normalization (including missing optional fields), cache TTL and
stale-fallback, catalog formatting with budget/favorites/restrictions,
search, and text validation. No network (fake client).

### 6. Rollout on 友.tw

1. Implement + tests; deploy to production connector dir.
2. Fetch the real catalog; Jim reviews the favorites shortlist.
3. Test: one reaction on Jim's note, one post using emoji (both through
   the normal approval flow), readback-verify rendering.
4. Push to GitHub; bump CHANGELOG (v1.1.0).

## Decisions needed from Jim

1. Reaction scope: reactions follow the reply policy (Jim direct,
   others draft-first), or reactions stay manual-only for now?
2. Favorites: which emojis should always be in the catalog? (Proposal:
   start from the ones already seen in use — ablobcatreachflip,
   ablobdundundun — plus a few blob/blackcat staples; Jim edits.)
3. Validation strictness: `--validate-emoji` on by default for
   notes-create/notes-reply, or opt-in?
