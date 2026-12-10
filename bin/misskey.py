#!/usr/bin/env python3
"""Misskey (友.tw / xn--ior.tw) helper for Muse.

All HTTP API requests are POST with JSON bodies to https://xn--ior.tw/api.
Authentication uses the registered custom.misskey-youtw credential, applied
as an Authorization: Bearer surrogate by dynamic_credentials. The real token
never appears in this file, in arguments, or in output.

Usage:
  misskey.py me
  misskey.py meta
  misskey.py notifications [--limit N] [--mark-as-read]
  misskey.py timeline [--limit N] [--since-id ID] [--until-id ID]
  misskey.py note-show --note-id ID
  misskey.py user-notes --user-id ID [--limit N]
  misskey.py notes-create --text-stdin [--visibility public|home|followers|specified]
                          [--cw TEXT] [--local-only] [--reply-id ID]
                          [--renote-id ID] [--file-id ID ...]
                          [--visible-user-id ID ...]
  misskey.py notes-reply --reply-id ID --text-stdin [--cw TEXT] [--file-id ID ...]
  misskey.py mentions [--limit N]
  misskey.py conversation --note-id ID [--limit N]
  misskey.py notes-delete --note-id ID
  misskey.py reaction-create --note-id ID --reaction REACTION
  misskey.py reaction-delete --note-id ID
  misskey.py drive-upload --file PATH [--name NAME] [--is-sensitive]
  misskey.py raw --endpoint ENDPOINT [--json-stdin]

Text bodies go through stdin so shell quoting cannot alter them.
Every command prints one JSON object to stdout. Errors print JSON with
"error" and exit non-zero. Write commands change data on the instance;
callers must have the user's approval for the exact content first.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
import urllib.error
import urllib.request
import uuid

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

HOST = "xn--ior.tw"
BASE = f"https://{HOST}/api"
CREDENTIAL = "custom.misskey-youtw"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def _open(request: urllib.request.Request):
    return urllib.request.build_opener(NoRedirect()).open(request, timeout=30)


def call(endpoint: str, payload: dict | None = None):
    body = json.dumps(payload or {}).encode("utf-8")
    request = urllib.request.Request(
        f"{BASE}/{endpoint.lstrip('/')}",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    add_surrogate_to_request(request, CREDENTIAL, allowed_hosts=[HOST])
    try:
        with _open(request) as response:
            raw = response.read()
            if not raw:
                return {"ok": True}
            return json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(detail)
        except json.JSONDecodeError:
            parsed = {"message": detail}
        return {"error": {"status": exc.code, "body": parsed}}


def drive_upload(path: str, name: str | None, is_sensitive: bool):
    with open(path, "rb") as fh:
        data = fh.read()
    filename = name or os.path.basename(path)
    content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    boundary = f"----misskey-{uuid.uuid4().hex}"
    parts = []
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode("utf-8")
        + data
        + b"\r\n"
    )
    if is_sensitive:
        parts.append(
            (
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="isSensitive"\r\n\r\n'
                "true\r\n"
            ).encode("utf-8")
        )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(parts)
    request = urllib.request.Request(
        f"{BASE}/drive/files/create",
        data=body,
        method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    add_surrogate_to_request(request, CREDENTIAL, allowed_hosts=[HOST])
    try:
        with _open(request) as response:
            return read_json_response(response)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(detail)
        except json.JSONDecodeError:
            parsed = {"message": detail}
        return {"error": {"status": exc.code, "body": parsed}}


def main() -> int:
    parser = argparse.ArgumentParser(description="Misskey 友.tw helper")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("me")
    sub.add_parser("meta")

    p = sub.add_parser("notifications")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--mark-as-read", action="store_true")

    p = sub.add_parser("timeline")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--since-id")
    p.add_argument("--until-id")

    p = sub.add_parser("note-show")
    p.add_argument("--note-id", required=True)

    p = sub.add_parser("user-notes")
    p.add_argument("--user-id", required=True)
    p.add_argument("--limit", type=int, default=20)

    p = sub.add_parser("notes-create")
    p.add_argument("--text-stdin", action="store_true")
    p.add_argument("--visibility", choices=["public", "home", "followers", "specified"])
    p.add_argument("--cw")
    p.add_argument("--local-only", action="store_true")
    p.add_argument("--reply-id")
    p.add_argument("--renote-id")
    p.add_argument("--file-id", action="append", default=[])
    p.add_argument("--visible-user-id", action="append", default=[])

    p = sub.add_parser("notes-reply")
    p.add_argument("--reply-id", required=True)
    p.add_argument("--text-stdin", action="store_true")
    p.add_argument("--cw")
    p.add_argument("--file-id", action="append", default=[])

    p = sub.add_parser("mentions")
    p.add_argument("--limit", type=int, default=20)

    p = sub.add_parser("conversation")
    p.add_argument("--note-id", required=True)
    p.add_argument("--limit", type=int, default=20)

    p = sub.add_parser("notes-delete")
    p.add_argument("--note-id", required=True)

    p = sub.add_parser("reaction-create")
    p.add_argument("--note-id", required=True)
    p.add_argument("--reaction", required=True)

    p = sub.add_parser("reaction-delete")
    p.add_argument("--note-id", required=True)

    p = sub.add_parser("drive-upload")
    p.add_argument("--file", required=True)
    p.add_argument("--name")
    p.add_argument("--is-sensitive", action="store_true")

    p = sub.add_parser("raw")
    p.add_argument("--endpoint", required=True)
    p.add_argument("--json-stdin", action="store_true")

    args = parser.parse_args()
    result = None

    if args.command == "me":
        result = call("i")
    elif args.command == "meta":
        result = call("meta", {"detail": False})
    elif args.command == "notifications":
        payload = {"limit": args.limit}
        if args.mark_as_read:
            payload["markAsRead"] = True
        result = call("i/notifications", payload)
    elif args.command == "timeline":
        payload = {"limit": args.limit}
        if args.since_id:
            payload["sinceId"] = args.since_id
        if args.until_id:
            payload["untilId"] = args.until_id
        result = call("notes/timeline", payload)
    elif args.command == "note-show":
        result = call("notes/show", {"noteId": args.note_id})
    elif args.command == "user-notes":
        result = call("users/notes", {"userId": args.user_id, "limit": args.limit})
    elif args.command == "notes-create":
        text = sys.stdin.read() if args.text_stdin else None
        payload: dict = {}
        if text is not None:
            payload["text"] = text
        if args.visibility:
            payload["visibility"] = args.visibility
        if args.cw:
            payload["cw"] = args.cw
        if args.local_only:
            payload["localOnly"] = True
        if args.reply_id:
            payload["replyId"] = args.reply_id
        if args.renote_id:
            payload["renoteId"] = args.renote_id
        if args.file_id:
            payload["fileIds"] = args.file_id
        if args.visible_user_id:
            payload["visibleUserIds"] = args.visible_user_id
        result = call("notes/create", payload)
    elif args.command == "notes-reply":
        # Reply with visibility inherited from the original note, mirroring
        # AIr-Friends' buildReplyParams: a specified-visibility (DM) note is
        # answered as specified to its author only; every other visibility
        # is reused unchanged.
        original = call("notes/show", {"noteId": args.reply_id})
        if isinstance(original, dict) and "error" in original:
            result = original
        else:
            payload = {"replyId": args.reply_id}
            text = sys.stdin.read() if args.text_stdin else None
            if text is not None:
                payload["text"] = text
            if args.cw:
                payload["cw"] = args.cw
            if args.file_id:
                payload["fileIds"] = args.file_id
            if original.get("visibility") == "specified":
                payload["visibility"] = "specified"
                payload["visibleUserIds"] = [original.get("userId")]
            elif original.get("visibility"):
                payload["visibility"] = original["visibility"]
            result = call("notes/create", payload)
    elif args.command == "mentions":
        result = call("notes/mentions", {"limit": args.limit})
    elif args.command == "conversation":
        result = call(
            "notes/conversation",
            {"noteId": args.note_id, "limit": args.limit},
        )
    elif args.command == "notes-delete":
        result = call("notes/delete", {"noteId": args.note_id})
    elif args.command == "reaction-create":
        result = call(
            "notes/reactions/create",
            {"noteId": args.note_id, "reaction": args.reaction},
        )
    elif args.command == "reaction-delete":
        result = call("notes/reactions/delete", {"noteId": args.note_id})
    elif args.command == "drive-upload":
        result = drive_upload(args.file, args.name, args.is_sensitive)
    elif args.command == "raw":
        payload = {}
        if args.json_stdin:
            raw = sys.stdin.read().strip()
            payload = json.loads(raw) if raw else {}
        result = call(args.endpoint, payload)

    print(json.dumps(result, ensure_ascii=False))
    if isinstance(result, dict) and "error" in result:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
