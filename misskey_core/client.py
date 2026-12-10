"""Misskey HTTP API client (transport-agnostic core).

All requests are POSTs with JSON bodies to ``https://<host>/api``.
Authentication is injected through an auth provider so this module knows
nothing about any particular credential system:

- a callable ``provider(request, credential_id, host)`` that mutates the
  ``urllib.request.Request`` to attach credentials, or
- an object with an ``apply(request, credential_id, host)`` method.

Every method returns the parsed JSON response. HTTP errors are returned
(not raised) as ``{"error": {"status": ..., "body": ...}}``, matching the
behavior of the original helper script. Redirects on authenticated
requests are refused.
"""

from __future__ import annotations

import json
import mimetypes
import os
import urllib.error
import urllib.request
import uuid

from .config import Config


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):  # noqa: D102
        raise RuntimeError("redirect refused, verify the endpoint")


def _default_opener():
    return urllib.request.build_opener(_NoRedirect())


def reply_visibility(original: dict) -> tuple[str | None, list | None]:
    """Visibility a reply to ``original`` should carry.

    Mirrors AIr-Friends' buildReplyParams: a specified-visibility (DM)
    note is answered as specified to its author only; every other
    visibility is reused unchanged. Returns ``(visibility,
    visible_user_ids)`` where either element may be None when the
    original note carries no visibility.
    """
    visibility = original.get("visibility")
    if visibility == "specified":
        return "specified", [original.get("userId")]
    if visibility:
        return visibility, None
    return None, None


def build_reply_payload(
    original: dict,
    *,
    text: str | None = None,
    cw: str | None = None,
    file_ids: list | None = None,
) -> dict:
    """Build a notes/create payload replying to ``original``."""
    payload: dict = {"replyId": original.get("id")}
    if text is not None:
        payload["text"] = text
    if cw:
        payload["cw"] = cw
    if file_ids:
        payload["fileIds"] = list(file_ids)
    visibility, visible_user_ids = reply_visibility(original)
    if visibility:
        payload["visibility"] = visibility
    if visible_user_ids is not None:
        payload["visibleUserIds"] = visible_user_ids
    return payload


class MisskeyClient:
    """HTTP API client for one Misskey instance and bot account."""

    def __init__(
        self,
        config: Config,
        auth_provider,
        *,
        opener=None,
        response_reader=None,
        timeout: int = 30,
    ) -> None:
        self.config = config
        self.auth_provider = auth_provider
        self._opener = opener or _default_opener()
        self._response_reader = response_reader
        self.timeout = timeout

    # -- transport ------------------------------------------------------

    def _apply_auth(self, request: urllib.request.Request) -> None:
        apply = getattr(self.auth_provider, "apply", None)
        if callable(apply):
            apply(request, self.config.http_credential, self.config.host)
        else:
            self.auth_provider(request, self.config.http_credential, self.config.host)

    def _open(self, request: urllib.request.Request):
        return self._opener.open(request, timeout=self.timeout)

    @staticmethod
    def _error_dict(exc: urllib.error.HTTPError) -> dict:
        detail = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(detail)
        except json.JSONDecodeError:
            parsed = {"message": detail}
        return {"error": {"status": exc.code, "body": parsed}}

    def call(self, endpoint: str, payload: dict | None = None):
        """POST one API endpoint and return the parsed JSON response."""
        body = json.dumps(payload or {}).encode("utf-8")
        request = urllib.request.Request(
            f"{self.config.api_base}/{endpoint.lstrip('/')}",
            data=body,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        self._apply_auth(request)
        try:
            with self._open(request) as response:
                raw = response.read()
                if not raw:
                    return {"ok": True}
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return self._error_dict(exc)

    # -- account / instance ---------------------------------------------

    def me(self):
        return self.call("i")

    def meta(self):
        return self.call("meta", {"detail": False})

    def fetch_emojis_raw(self):
        """Return the raw ``POST /emojis`` response (see misskey_core.emojis)."""
        return self.call("emojis", {})

    def notifications(self, limit: int = 20, mark_as_read: bool = False):
        payload = {"limit": limit}
        if mark_as_read:
            payload["markAsRead"] = True
        return self.call("i/notifications", payload)

    def timeline(self, limit: int = 20, since_id=None, until_id=None):
        payload = {"limit": limit}
        if since_id:
            payload["sinceId"] = since_id
        if until_id:
            payload["untilId"] = until_id
        return self.call("notes/timeline", payload)

    # -- notes ----------------------------------------------------------

    def note_show(self, note_id: str):
        return self.call("notes/show", {"noteId": note_id})

    def user_notes(self, user_id: str, limit: int = 20):
        return self.call("users/notes", {"userId": user_id, "limit": limit})

    def notes_create(
        self,
        *,
        text: str | None = None,
        visibility: str | None = None,
        cw: str | None = None,
        local_only: bool = False,
        reply_id: str | None = None,
        renote_id: str | None = None,
        file_ids: list | None = None,
        visible_user_ids: list | None = None,
    ):
        payload: dict = {}
        if text is not None:
            payload["text"] = text
        if visibility:
            payload["visibility"] = visibility
        if cw:
            payload["cw"] = cw
        if local_only:
            payload["localOnly"] = True
        if reply_id:
            payload["replyId"] = reply_id
        if renote_id:
            payload["renoteId"] = renote_id
        if file_ids:
            payload["fileIds"] = list(file_ids)
        if visible_user_ids:
            payload["visibleUserIds"] = list(visible_user_ids)
        return self.call("notes/create", payload)

    def notes_reply(
        self,
        reply_id: str,
        *,
        text: str | None = None,
        cw: str | None = None,
        file_ids: list | None = None,
    ):
        """Reply to a note, inheriting its visibility (see reply_visibility)."""
        original = self.note_show(reply_id)
        if isinstance(original, dict) and "error" in original:
            return original
        payload = build_reply_payload(
            original, text=text, cw=cw, file_ids=file_ids
        )
        # The payload must reference the requested note id even if the
        # fetched note object were to disagree.
        payload["replyId"] = reply_id
        return self.call("notes/create", payload)

    def mentions(self, limit: int = 20):
        return self.call("notes/mentions", {"limit": limit})

    def conversation(self, note_id: str, limit: int = 20):
        return self.call("notes/conversation", {"noteId": note_id, "limit": limit})

    def notes_delete(self, note_id: str):
        return self.call("notes/delete", {"noteId": note_id})

    # -- reactions --------------------------------------------------------

    def reaction_create(self, note_id: str, reaction: str):
        return self.call(
            "notes/reactions/create", {"noteId": note_id, "reaction": reaction}
        )

    def reaction_delete(self, note_id: str):
        return self.call("notes/reactions/delete", {"noteId": note_id})

    # -- drive ------------------------------------------------------------

    def drive_upload(self, path: str, name: str | None = None, is_sensitive: bool = False):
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
            f"{self.config.api_base}/drive/files/create",
            data=body,
            method="POST",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        self._apply_auth(request)
        try:
            with self._open(request) as response:
                if self._response_reader is not None:
                    return self._response_reader(response)
                raw = response.read()
                if not raw:
                    return {"ok": True}
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return self._error_dict(exc)

    # -- raw ---------------------------------------------------------------

    def raw(self, endpoint: str, payload: dict | None = None):
        return self.call(endpoint, payload or {})
