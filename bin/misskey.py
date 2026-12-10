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
                          [--visible-user-id ID ...]
  misskey.py [--config PATH] notes-reply --reply-id ID --text-stdin [--cw TEXT] [--file-id ID ...]
  misskey.py [--config PATH] mentions [--limit N]
  misskey.py [--config PATH] conversation --note-id ID [--limit N]
  misskey.py [--config PATH] notes-delete --note-id ID
  misskey.py [--config PATH] reaction-create --note-id ID --reaction REACTION
  misskey.py [--config PATH] reaction-delete --note-id ID
  misskey.py [--config PATH] drive-upload --file PATH [--name NAME] [--is-sensitive]
  misskey.py [--config PATH] raw --endpoint ENDPOINT [--json-stdin]

The config path comes from --config, the MISSKEY_CONNECTOR_CONFIG
environment variable, or config.json next to the repository root.
Text bodies go through stdin so shell quoting cannot alter them.
Every command prints one JSON object to stdout. Errors print JSON with
"error" and exit non-zero. Write commands change data on the instance;
callers must have the user's approval for the exact content first.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from muse_adapter import build_client, load_connector_config  # noqa: E402
from misskey_core import ConfigError  # noqa: E402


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

    p = sub.add_parser("notes-reply", parents=[common])
    p.add_argument("--reply-id", required=True)
    p.add_argument("--text-stdin", action="store_true")
    p.add_argument("--cw")
    p.add_argument("--file-id", action="append", default=[])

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

    p = sub.add_parser("reaction-delete", parents=[common])
    p.add_argument("--note-id", required=True)

    p = sub.add_parser("drive-upload", parents=[common])
    p.add_argument("--file", required=True)
    p.add_argument("--name")
    p.add_argument("--is-sensitive", action="store_true")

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
    elif args.command == "notes-reply":
        text = sys.stdin.read() if args.text_stdin else None
        result = client.notes_reply(
            args.reply_id, text=text, cw=args.cw, file_ids=args.file_id
        )
    elif args.command == "mentions":
        result = client.mentions(args.limit)
    elif args.command == "conversation":
        result = client.conversation(args.note_id, args.limit)
    elif args.command == "notes-delete":
        result = client.notes_delete(args.note_id)
    elif args.command == "reaction-create":
        result = client.reaction_create(args.note_id, args.reaction)
    elif args.command == "reaction-delete":
        result = client.reaction_delete(args.note_id)
    elif args.command == "drive-upload":
        result = client.drive_upload(args.file, args.name, args.is_sensitive)
    elif args.command == "raw":
        payload = {}
        if args.json_stdin:
            raw = sys.stdin.read().strip()
            payload = json.loads(raw) if raw else {}
        result = client.raw(args.endpoint, payload)

    print(json.dumps(result, ensure_ascii=False))
    if isinstance(result, dict) and "error" in result:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
