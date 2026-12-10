"""Custom emoji catalog support (instance-agnostic core).

Misskey instances expose their custom emojis through the public
``POST /emojis`` endpoint. This module normalizes that list, caches it
in the state directory, renders an agent-ready catalog, and validates
draft text so the agent only uses emoji that actually exist.

The design follows jim60105/AIr-Friends (``fetchEmojis`` plus the
context assembler's emoji section): entries carry text/reaction usage
forms and reaction-availability metadata, the catalog is grouped by
category with restriction annotations, and a failed fetch falls back to
the stale cache. Unicode emoji need no listing and are always usable.

Token shape: a custom emoji token is ``:name:`` where the name uses
letters, digits, ``_``, ``+`` and ``-``. Validation only treats a
``:name:`` run as a token when the colons are not glued to name
characters, so times (``12:30``) and ratios (``a:b:c``) are not
flagged. A URL path segment shaped like ``:name:`` will be flagged;
that is accepted, because such segments are rare and the fix (reword
or opt out) is cheap.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path

CACHE_FILENAME = "emojis-cache.json"
DEFAULT_TTL_HOURS = 24
DEFAULT_MAX_CATALOG = 120
UNCATEGORIZED = "Uncategorized"

_NAME_RE = re.compile(r"[A-Za-z0-9_+\-]+")
_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_+\-]):([A-Za-z0-9_+\-]+):(?![A-Za-z0-9_+\-])")
_TOKEN_FULL_RE = re.compile(r":([A-Za-z0-9_+\-]+):")

CATALOG_LEGEND = (
    "Use only listed custom emoji inline when they fit, copied exactly "
    "as `:name:`. The same `:name:` works as a reaction unless a "
    "restriction note says otherwise. Unicode emoji need no listing."
)


class EmojiFetchError(RuntimeError):
    """Raised when the emoji list cannot be fetched and no cache exists."""


@dataclass(frozen=True)
class Emoji:
    """One custom emoji from the instance catalog."""

    name: str
    category: str | None = None
    aliases: tuple[str, ...] = ()
    url: str | None = None
    is_sensitive: bool = False
    local_only: bool = False
    role_ids_reaction: tuple[str, ...] = ()

    @property
    def use_in_text(self) -> str:
        return f":{self.name}:"

    @property
    def use_as_reaction(self) -> str:
        return f":{self.name}:"

    @property
    def role_restricted(self) -> bool:
        return bool(self.role_ids_reaction)

    @property
    def reaction_restricted(self) -> bool:
        """True when the instance metadata bars this emoji as a reaction."""
        return self.is_sensitive or self.role_restricted

    def restriction_note(self) -> str | None:
        parts = []
        if self.is_sensitive:
            parts.append("sensitive")
        if self.role_restricted:
            parts.append("role-restricted")
        return ", ".join(parts) if parts else None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "category": self.category,
            "aliases": list(self.aliases),
            "url": self.url,
            "is_sensitive": self.is_sensitive,
            "local_only": self.local_only,
            "role_ids_reaction": list(self.role_ids_reaction),
        }

    @classmethod
    def from_dict(cls, data: object) -> "Emoji | None":
        if not isinstance(data, dict):
            return None
        name = data.get("name")
        if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
            return None
        category = data.get("category")
        if not isinstance(category, str) or not category:
            category = None
        aliases_raw = data.get("aliases")
        aliases = (
            tuple(a for a in aliases_raw if isinstance(a, str) and a)
            if isinstance(aliases_raw, list)
            else ()
        )
        url = data.get("url")
        if not isinstance(url, str) or not url:
            url = None
        roles_raw = data.get("role_ids_reaction")
        roles = (
            tuple(r for r in roles_raw if isinstance(r, str) and r)
            if isinstance(roles_raw, list)
            else ()
        )
        return cls(
            name=name,
            category=category,
            aliases=aliases,
            url=url,
            is_sensitive=data.get("is_sensitive") is True,
            local_only=data.get("local_only") is True,
            role_ids_reaction=roles,
        )


def _normalize_entry(entry: object) -> Emoji | None:
    if not isinstance(entry, dict):
        return None
    roles_raw = entry.get("roleIdsThatCanBeUsedThisEmojiAsReaction")
    roles = (
        [r for r in roles_raw if isinstance(r, str) and r]
        if isinstance(roles_raw, list)
        else []
    )
    return Emoji.from_dict(
        {
            "name": entry.get("name"),
            "category": entry.get("category"),
            "aliases": entry.get("aliases"),
            "url": entry.get("url"),
            "is_sensitive": entry.get("isSensitive") is True,
            "local_only": entry.get("localOnly") is True,
            "role_ids_reaction": roles,
        }
    )


def normalize_emojis(raw_list: object) -> list[Emoji]:
    """Normalize the ``emojis`` list from ``POST /emojis``.

    Entries missing a usable name are skipped; duplicate names keep the
    first occurrence. Optional metadata fields (``isSensitive``,
    ``localOnly``, ``roleIdsThatCanBeUsedThisEmojiAsReaction``) may be
    absent on older Misskey versions and default to unrestricted.
    """
    if not isinstance(raw_list, list):
        return []
    emojis: list[Emoji] = []
    seen: set[str] = set()
    for entry in raw_list:
        emoji = _normalize_entry(entry)
        if emoji is None or emoji.name in seen:
            continue
        seen.add(emoji.name)
        emojis.append(emoji)
    return emojis


# -- cache ---------------------------------------------------------------


@dataclass
class EmojiCache:
    fetched_at: float
    emojis: list[Emoji]

    def is_fresh(self, ttl_hours: float, now: float | None = None) -> bool:
        if now is None:
            now = time.time()
        return (now - self.fetched_at) < ttl_hours * 3600

    def save(self, state_dir: str | Path) -> Path:
        state_path = Path(state_dir)
        state_path.mkdir(parents=True, exist_ok=True)
        path = state_path / CACHE_FILENAME
        payload = {
            "fetched_at": self.fetched_at,
            "emojis": [e.to_dict() for e in self.emojis],
        }
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        tmp.replace(path)
        return path

    @classmethod
    def load(cls, state_dir: str | Path) -> "EmojiCache | None":
        path = Path(state_dir) / CACHE_FILENAME
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(data, dict):
            return None
        fetched_at = data.get("fetched_at")
        raw_emojis = data.get("emojis")
        if not isinstance(fetched_at, (int, float)) or not isinstance(raw_emojis, list):
            return None
        emojis = []
        for entry in raw_emojis:
            emoji = Emoji.from_dict(entry)
            if emoji is not None:
                emojis.append(emoji)
        return cls(fetched_at=float(fetched_at), emojis=emojis)


def _fetch(client) -> list[Emoji]:
    try:
        response = client.fetch_emojis_raw()
    except Exception as exc:  # transport errors surface as fetch failure
        raise EmojiFetchError(f"emoji fetch failed: {exc}") from exc
    if not isinstance(response, dict) or "error" in response:
        detail = ""
        if isinstance(response, dict):
            detail = f": {json.dumps(response.get('error'), ensure_ascii=False)}"
        raise EmojiFetchError(f"emoji fetch failed{detail}")
    raw_list = response.get("emojis")
    if not isinstance(raw_list, list):
        raise EmojiFetchError("emoji fetch failed: response has no 'emojis' list")
    return normalize_emojis(raw_list)


def load_emojis(
    client,
    state_dir: str | Path,
    ttl_hours: float = DEFAULT_TTL_HOURS,
    *,
    force_refresh: bool = False,
    now: float | None = None,
) -> tuple[list[Emoji], str]:
    """Load the emoji catalog, using the state-dir cache when fresh.

    Returns ``(emojis, source)`` where source is ``"cache"``,
    ``"fetch"`` or ``"stale-cache"`` (fetch failed, stale cache used).
    Raises :class:`EmojiFetchError` when the fetch fails and no cache
    exists.
    """
    if now is None:
        now = time.time()
    cache = EmojiCache.load(state_dir)
    if cache is not None and not force_refresh and cache.is_fresh(ttl_hours, now):
        return cache.emojis, "cache"
    try:
        emojis = _fetch(client)
    except EmojiFetchError:
        if cache is not None:
            return cache.emojis, "stale-cache"
        raise
    EmojiCache(fetched_at=now, emojis=emojis).save(state_dir)
    return emojis, "fetch"


# -- search and validation -------------------------------------------------


def find_emojis(emojis: list[Emoji], query: str) -> list[Emoji]:
    """Case-insensitive substring search over name, aliases, category."""
    needle = (query or "").strip().lower()
    if not needle:
        return list(emojis)
    matches = []
    for emoji in emojis:
        haystacks = [emoji.name.lower(), (emoji.category or "").lower()]
        haystacks.extend(a.lower() for a in emoji.aliases)
        if any(needle in h for h in haystacks):
            matches.append(emoji)
    return matches


def validate_text(emojis: list[Emoji], text: str | None) -> list[str]:
    """Return sorted unknown ``:name:`` tokens found in ``text``."""
    if not text:
        return []
    known = {e.name for e in emojis}
    return sorted({t for t in _TOKEN_RE.findall(text) if t not in known})


def validate_reaction(emojis: list[Emoji], reaction: str) -> str | None:
    """Return an error message when ``reaction`` is unusable, else None.

    Anything not shaped like ``:name:`` (unicode emoji, bare words) is
    left to the server. A ``:name:`` reaction must exist in the catalog
    and carry no reaction restriction in the instance metadata.
    """
    match = _TOKEN_FULL_RE.fullmatch((reaction or "").strip())
    if match is None:
        return None
    name = match.group(1)
    by_name = {e.name: e for e in emojis}
    emoji = by_name.get(name)
    if emoji is None:
        return f"unknown custom emoji :{name}: (not in the instance catalog)"
    note = emoji.restriction_note()
    if note:
        return f":{name}: cannot be used as a reaction (reaction restricted: {note})"
    return None


# -- catalog rendering -------------------------------------------------------


def _emoji_row(emoji: Emoji) -> str:
    note = emoji.restriction_note()
    if note:
        return f"{emoji.use_in_text} (reaction restricted: {note})"
    return emoji.use_in_text


def _grouped(emojis: list[Emoji]) -> list[tuple[str, list[Emoji]]]:
    groups: dict[str, list[Emoji]] = {}
    for emoji in emojis:
        groups.setdefault(emoji.category or UNCATEGORIZED, []).append(emoji)
    ordered = sorted(groups.items(), key=lambda kv: (kv[0] == UNCATEGORIZED, kv[0].lower()))
    return [
        (category, sorted(members, key=lambda e: e.name.lower()))
        for category, members in ordered
    ]


def format_catalog(
    emojis: list[Emoji],
    max_entries: int = DEFAULT_MAX_CATALOG,
    favorites: list[str] | tuple[str, ...] = (),
) -> str:
    """Render the agent-ready emoji catalog as markdown.

    Favorites present in the catalog come first, in favorites order.
    When the catalog fits ``max_entries`` every emoji is listed grouped
    by category; otherwise only favorites plus per-category counts are
    shown, with a pointer to search. Ordering is deterministic.
    """
    by_name = {e.name: e for e in emojis}
    favorite_emojis = [by_name[name] for name in favorites if name in by_name]

    lines = ["## Available custom emojis", "", CATALOG_LEGEND, ""]
    if favorite_emojis:
        lines.append("### Favorites")
        lines.append(" ".join(_emoji_row(e) for e in favorite_emojis))
        lines.append("")

    if len(emojis) <= max_entries:
        for category, members in _grouped(emojis):
            lines.append(f"### {category} ({len(members)})")
            lines.append(" ".join(_emoji_row(e) for e in members))
            lines.append("")
    else:
        lines.append("### Categories")
        for category, members in _grouped(emojis):
            lines.append(f"- {category}: {len(members)}")
        lines.append("")
        lines.append(
            f"This instance has {len(emojis)} custom emojis, more than the "
            f"catalog limit of {max_entries}. Use `emojis --search <keyword>` "
            "or `emojis --category <name>` to find more."
        )
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"
