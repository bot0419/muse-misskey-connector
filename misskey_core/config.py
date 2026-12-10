"""Configuration loading and validation for the Misskey connector.

The connector is configured by a single JSON file so any Misskey instance
can be targeted without code changes. Only the Python standard library is
used. Example:

    {
      "instance": {"host": "misskey.example.com"},
      "account": {"username": "mybot"},
      "owner": {"user_id": "9abc..."},
      "credentials": {
        "http": "custom.misskey-example",
        "stream": "custom.misskey-example-stream"
      },
      "paths": {"state_dir": "./state"},
      "behavior": {"direct_reply_owner": true, "reply_language": "en"}
    }

Relative ``paths.state_dir`` values resolve against the directory that
contains the config file.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

_HOST_RE = re.compile(
    r"^(?=.{1,253}$)([a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)"
    r"(\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+$"
)

DEFAULT_HTTP_CREDENTIAL = "custom.misskey"
DEFAULT_STREAM_CREDENTIAL = "custom.misskey-stream"
DEFAULT_STATE_DIR = "./state"
DEFAULT_REPLY_LANGUAGE = "en"


class ConfigError(ValueError):
    """Raised when a connector config is missing or invalid."""


class Config:
    """Validated connector configuration."""

    def __init__(
        self,
        *,
        host: str,
        username: str,
        owner_user_id: str,
        http_credential: str = DEFAULT_HTTP_CREDENTIAL,
        stream_credential: str = DEFAULT_STREAM_CREDENTIAL,
        state_dir: str = DEFAULT_STATE_DIR,
        direct_reply_owner: bool = True,
        reply_language: str = DEFAULT_REPLY_LANGUAGE,
        base_dir: Path | None = None,
    ) -> None:
        self.host = host
        self.username = username
        self.owner_user_id = owner_user_id
        self.http_credential = http_credential
        self.stream_credential = stream_credential
        self.direct_reply_owner = direct_reply_owner
        self.reply_language = reply_language
        self.base_dir = Path(base_dir) if base_dir is not None else Path.cwd()
        state_path = Path(state_dir).expanduser()
        if not state_path.is_absolute():
            state_path = self.base_dir / state_path
        self.state_dir = state_path
        self._validate()

    # -- derived values -------------------------------------------------

    @property
    def api_base(self) -> str:
        return f"https://{self.host}/api"

    @property
    def queue_file(self) -> Path:
        return self.state_dir / "stream-events.jsonl"

    @property
    def state_file(self) -> Path:
        return self.state_dir / "stream-state.json"

    @property
    def status_file(self) -> Path:
        return self.state_dir / "stream-status.json"

    @property
    def processed_file(self) -> Path:
        return self.state_dir / "stream-processed-keys.txt"

    # -- validation -----------------------------------------------------

    def _validate(self) -> None:
        problems: list[str] = []

        if not isinstance(self.host, str) or not _HOST_RE.match(self.host or ""):
            problems.append(
                "instance.host must be a bare hostname like "
                "'misskey.example.com' (no scheme, no port, no path)"
            )
        if (
            not isinstance(self.username, str)
            or not self.username
            or any(ch in self.username for ch in "@ \t\r\n")
        ):
            problems.append(
                "account.username must be the bot account's username "
                "without '@' or whitespace"
            )
        if not isinstance(self.owner_user_id, str) or not self.owner_user_id:
            problems.append(
                "owner.user_id must be the Misskey user id of the account "
                "owner (used to recognize owner mentions)"
            )
        for field, value in (
            ("credentials.http", self.http_credential),
            ("credentials.stream", self.stream_credential),
        ):
            if not isinstance(value, str) or not value:
                problems.append(f"{field} must be a non-empty credential id")
        if not isinstance(self.direct_reply_owner, bool):
            problems.append("behavior.direct_reply_owner must be true or false")
        if not isinstance(self.reply_language, str) or not self.reply_language:
            problems.append("behavior.reply_language must be a non-empty string")

        if problems:
            raise ConfigError(
                "invalid Misskey connector config:\n- " + "\n- ".join(problems)
            )

    def to_dict(self) -> dict:
        return {
            "instance": {"host": self.host},
            "account": {"username": self.username},
            "owner": {"user_id": self.owner_user_id},
            "credentials": {
                "http": self.http_credential,
                "stream": self.stream_credential,
            },
            "paths": {"state_dir": str(self.state_dir)},
            "behavior": {
                "direct_reply_owner": self.direct_reply_owner,
                "reply_language": self.reply_language,
            },
        }


def _require_mapping(data: dict, key: str) -> dict:
    value = data.get(key, {})
    if not isinstance(value, dict):
        raise ConfigError(f"config section '{key}' must be a JSON object")
    return value


def config_from_dict(data: object, base_dir: Path | None = None) -> Config:
    """Build a validated Config from a parsed JSON object."""
    if not isinstance(data, dict):
        raise ConfigError("config root must be a JSON object")

    instance = _require_mapping(data, "instance")
    account = _require_mapping(data, "account")
    owner = _require_mapping(data, "owner")
    credentials = _require_mapping(data, "credentials")
    paths = _require_mapping(data, "paths")
    behavior = _require_mapping(data, "behavior")

    state_dir = paths.get("state_dir", DEFAULT_STATE_DIR)
    if not isinstance(state_dir, str) or not state_dir:
        raise ConfigError("paths.state_dir must be a non-empty string")

    return Config(
        host=instance.get("host", ""),
        username=account.get("username", ""),
        owner_user_id=owner.get("user_id", ""),
        http_credential=credentials.get("http", DEFAULT_HTTP_CREDENTIAL),
        stream_credential=credentials.get("stream", DEFAULT_STREAM_CREDENTIAL),
        state_dir=state_dir,
        direct_reply_owner=behavior.get("direct_reply_owner", True),
        reply_language=behavior.get("reply_language", DEFAULT_REPLY_LANGUAGE),
        base_dir=base_dir,
    )


def load_config(path: str | Path) -> Config:
    """Load and validate a connector config from a JSON file."""
    config_path = Path(path).expanduser()
    try:
        raw = config_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"cannot read config file {config_path}: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"config file {config_path} is not valid JSON: {exc}") from exc
    return config_from_dict(data, base_dir=config_path.resolve().parent)
