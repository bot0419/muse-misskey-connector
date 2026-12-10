#!/usr/bin/env python3
"""Misskey helper for Muse (any instance, driven by config.json).

All HTTP API requests are POST with JSON bodies to https://<host>/api.
Authentication uses the Muse credential named in the config, applied as
an Authorization: Bearer surrogate by dynamic_credentials. The real
token never appears in this file, in arguments, or in output.

Usage:
  misskey.py [--config PATH] me
  misskey.py [--config PATH] meta
  misskey.py [--config PATH] notifications [--limit N] [--mark-as-read]
  misskey.py [--config PATH] timeline [--limit N] [--since-id ID] [--until-id ID]
  misskey.py [--config PATH] note-show --note-id ID
  misskey.py [--config PATH] user-notes --user-id ID [--limit N]
  misskey.py [--config PATH] notes-create --text-stdin [--visibility public|home|followers|specified]
                          [--cw TEXT] [--local-only] [--reply-id ID]
                          [--renote-id ID] [--file-id ID ...]
                          [--visible-user-id ID ...] [--no-validate-emoji]
  misskey.py [--config PATH] notes-reply --reply-id ID --text-stdin [--cw TEXT] [--file-id ID ...]
                          [--no-validate-emoji]
  misskey.py [--config PATH] mentions [--limit N]
  misskey.py [--config PATH] conversation --note-id ID [--limit N]
  misskey.py [--config PATH] notes-delete --note-id ID
  misskey.py [--config PATH] reaction-create --note-id ID --reaction REACTION [--no-validate-emoji]
  misskey.py [--config PATH] reaction-delete --note-id ID
  misskey.py [--config PATH] drive-upload --file PATH [--name NAME] [--is-sensitive]
  misskey.py [--config PATH] emojis [--search QUERY] [--category NAME]
                          [--format text|json] [--refresh]
  misskey.py [--config PATH] emojis-catalog [--max N] [--refresh]
  misskey.py [--config PATH] emojis-refresh
  misskey.py [--config PATH] raw --endpoint ENDPOINT [--json-stdin]

The config path comes from --config, the MISSKEY_CONNECTOR_CONFIG
environment variable, or config.json next to the repository root.
Text bodies go through stdin so shell quoting cannot alter them.
Every command prints one JSON object to stdout, except emojis-catalog,
which prints the markdown emoji catalog for the agent to read. Errors
print JSON with "error" and exit non-zero. Write commands change data
on the instance; callers must have the user's approval for the exact
content first.

Custom emoji validation is on by default when the config's emoji
section is enabled: notes-create and notes-reply reject text or CW
containing unknown :name: tokens, and reaction-create rejects unknown
or reaction-restricted :name: reactions. Pass --no-validate-emoji to
opt out. When the emoji list cannot be fetched and no cache exists,
validation is skipped and the success output carries
"emoji_validation": "skipped".
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from muse_adapter import build_client, load_connector_config  # noqa: E402
from misskey_core import (  # noqa: E402
    ConfigError,
    EmojiFetchError,
    find_emojis,
    format_catalog,
    load_emojis,
    validate_reaction,
    validate_text,
)


def _print_json(result) -> int:
    print(json.dumps(result, ensure_ascii=False))
    if isinstance(result, dict) and "error" in result:
        return 1
    return 0


def _load_catalog(config, client, refresh: bool = False):
    """Return (emojis, source) or (None, error_message) on fetch failure."""
    try:
        return load_emojis(
            client,
            config.state_dir,
            config.emoji_cache_ttl_hours,
            force_refresh=refresh,
        )
    except EmojiFetchError as exc:
        return None, str(exc)


def _validate_note_emoji(config, client, args, *texts):
    """Validate :name: tokens in note text/CW.

    Returns (error_result, skipped): error_result is a JSON-ready dict
    when validation fails and the note must not be sent; skipped is
    True when validation could not run (fetch failed, no cache).
    """
    if not config.emoji_enabled or args.no_validate_emoji:
        return None, False
    combined = "\n".join(t for t in texts if t)
    if not combined:
        return None, False
    emojis, _source = _load_catalog(config, client)
    if emojis is None:
        return None, True
    unknown = validate_text(emojis, combined)
    if unknown:
        return {"error": {"unknown_emoji": unknown}}, False
    return None, False


def _mark_skipped(result, skipped: bool):
    if skipped and isinstance(result, dict) and "error" not in result:
        result = {**result, "emoji_validation": "skipped"}
    return result


def main() -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", default=argparse.SUPPRESS)

    parser = argparse.ArgumentParser(description="Misskey helper for Muse")
    parser.add_argument("--config")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("me", parents=[common])
    sub.add_parser("meta", parents=[common])

    p = sub.add_parser("notifications", parents=[common])
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--mark-as-read", action="store_true")

    p = sub.add_parser("timeline", parents=[common])
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--since-id")
    p.add_argument("--until-id")

    p = sub.add_parser("note-show", parents=[common])
    p.add_argument("--note-id", required=True)

    p = sub.add_parser("user-notes", parents=[common])
    p.add_argument("--user-id", required=True)
    p.add_argument("--limit", type=int, default=20)

    p = sub.add_parser("notes-create", parents=[common])
    p.add_argument("--text-stdin", action="store_true")
    p.add_argument("--visibility", choices=["public", "home", "followers", "specified"])
    p.add_argument("--cw")
    p.add_argument("--local-only", action="store_true")
    p.add_argument("--reply-id")
    p.add_argument("--renote-id")
    p.add_argument("--file-id", action="append", default=[])
    p.add_argument("--visible-user-id", action="append", default=[])
    p.add_argument(
        "--no-validate-emoji",
        action="store_true",
        help="skip custom emoji validation of the text and CW",
    )

    p = sub.add_parser("notes-reply", parents=[common])
    p.add_argument("--reply-id", required=True)
    p.add_argument("--text-stdin", action="store_true")
    p.add_argument("--cw")
    p.add_argument("--file-id", action="append", default=[])
    p.add_argument(
        "--no-validate-emoji",
        action="store_true",
        help="skip custom emoji validation of the text and CW",
    )

    p = sub.add_parser("mentions", parents=[common])
    p.add_argument("--limit", type=int, default=20)

    p = sub.add_parser("conversation", parents=[common])
    p.add_argument("--note-id", required=True)
    p.add_argument("--limit", type=int, default=20)

    p = sub.add_parser("notes-delete", parents=[common])
    p.add_argument("--note-id", required=True)

    p = sub.add_parser("reaction-create", parents=[common])
    p.add_argument("--note-id", required=True)
    p.add_argument("--reaction", required=True)
    p.add_argument(
        "--no-validate-emoji",
        action="store_true",
        help="skip custom emoji validation of the reaction",
    )

    p = sub.add_parser("reaction-delete", parents=[common])
    p.add_argument("--note-id", required=True)

    p = sub.add_parser("drive-upload", parents=[common])
    p.add_argument("--file", required=True)
    p.add_argument("--name")
    p.add_argument("--is-sensitive", action="store_true")

    p = sub.add_parser("emojis", parents=[common])
    p.add_argument("--search", help="substring match over name, aliases, category")
    p.add_argument("--category", help="only this category (exact, case-insensitive)")
    p.add_argument("--format", choices=["text", "json"], default="text")
    p.add_argument("--refresh", action="store_true", help="refetch before listing")

    p = sub.add_parser("emojis-catalog", parents=[common])
    p.add_argument("--max", type=int, help="catalog entry limit (default: config)")
    p.add_argument("--refresh", action="store_true", help="refetch before rendering")

    sub.add_parser("emojis-refresh", parents=[common])

    p = sub.add_parser("raw", parents=[common])
    p.add_argument("--endpoint", required=True)
    p.add_argument("--json-stdin", action="store_true")

    args = parser.parse_args()

    try:
        config = load_connector_config(getattr(args, "config", None))
    except ConfigError as exc:
        print(json.dumps({"error": {"config": str(exc)}}, ensure_ascii=False))
        return 1
    client = build_client(config)
    result = None

    if args.command == "me":
        result = client.me()
    elif args.command == "meta":
        result = client.meta()
    elif args.command == "notifications":
        result = client.notifications(args.limit, args.mark_as_read)
    elif args.command == "timeline":
        result = client.timeline(args.limit, args.since_id, args.until_id)
    elif args.command == "note-show":
        result = client.note_show(args.note_id)
    elif args.command == "user-notes":
        result = client.user_notes(args.user_id, args.limit)
    elif args.command == "notes-create":
        text = sys.stdin.read() if args.text_stdin else None
        error, skipped = _validate_note_emoji(config, client, args, text, args.cw)
        if error is not None:
            return _print_json(error)
        result = client.notes_create(
            text=text,
            visibility=args.visibility,
            cw=args.cw,
            local_only=args.local_only,
            reply_id=args.reply_id,
            renote_id=args.renote_id,
            file_ids=args.file_id,
            visible_user_ids=args.visible_user_id,
        )
        result = _mark_skipped(result, skipped)
    elif args.command == "notes-reply":
        text = sys.stdin.read() if args.text_stdin else None
        error, skipped = _validate_note_emoji(config, client, args, text, args.cw)
        if error is not None:
            return _print_json(error)
        result = client.notes_reply(
            args.reply_id, text=text, cw=args.cw, file_ids=args.file_id
        )
        result = _mark_skipped(result, skipped)
    elif args.command == "mentions":
        result = client.mentions(args.limit)
    elif args.command == "conversation":
        result = client.conversation(args.note_id, args.limit)
    elif args.command == "notes-delete":
        result = client.notes_delete(args.note_id)
    elif args.command == "reaction-create":
        skipped = False
        if config.emoji_enabled and not args.no_validate_emoji:
            emojis, _source = _load_catalog(config, client)
            if emojis is None:
                skipped = True
            else:
                problem = validate_reaction(emojis, args.reaction)
                if problem is not None:
                    return _print_json({"error": {"invalid_reaction": problem}})
        result = client.reaction_create(args.note_id, args.reaction)
        result = _mark_skipped(result, skipped)
    elif args.command == "reaction-delete":
        result = client.reaction_delete(args.note_id)
    elif args.command == "drive-upload":
        result = client.drive_upload(args.file, args.name, args.is_sensitive)
    elif args.command == "emojis":
        emojis, source = _load_catalog(config, client, refresh=args.refresh)
        if emojis is None:
            return _print_json({"error": {"emoji_fetch": source}})
        if args.category:
            wanted = args.category.lower()
            emojis = [
                e
                for e in emojis
                if (e.category or "Uncategorized").lower() == wanted
            ]
        if args.search:
            emojis = find_emojis(emojis, args.search)
        if args.format == "json":
            result = {
                "count": len(emojis),
                "source": source,
                "emojis": [
                    {
                        "name": e.name,
                        "use_in_text": e.use_in_text,
                        "category": e.category,
                        "aliases": list(e.aliases),
                        "is_sensitive": e.is_sensitive,
                        "local_only": e.local_only,
                        "role_ids_reaction": list(e.role_ids_reaction),
                    }
                    for e in emojis
                ],
            }
        else:
            for e in emojis:
                note = e.restriction_note()
                suffix = f" (reaction restricted: {note})" if note else ""
                print(f"{e.use_in_text}{suffix}")
            return 0
    elif args.command == "emojis-catalog":
        emojis, source = _load_catalog(config, client, refresh=args.refresh)
        if emojis is None:
            return _print_json({"error": {"emoji_fetch": source}})
        max_entries = args.max if args.max is not None else config.emoji_max_catalog
        sys.stdout.write(
            format_catalog(emojis, max_entries=max_entries, favorites=config.emoji_favorites)
        )
        return 0
    elif args.command == "emojis-refresh":
        emojis, source = _load_catalog(config, client, refresh=True)
        if emojis is None:
            return _print_json({"error": {"emoji_fetch": source}})
        result = {"refreshed": True, "count": len(emojis), "source": source}
    elif args.command == "raw":
        payload = {}
        if args.json_stdin:
            raw = sys.stdin.read().strip()
            payload = json.loads(raw) if raw else {}
        result = client.raw(args.endpoint, payload)

    return _print_json(result)


if __name__ == "__main__":
    raise SystemExit(main())
