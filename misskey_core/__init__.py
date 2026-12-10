"""Core Misskey logic for the Muse Misskey connector.

This package is instance-agnostic and Muse-agnostic: configuration comes
from :mod:`misskey_core.config`, HTTP auth and streaming auth are injected
by the adapter in ``bin/``.
"""

__version__ = "1.0.0"

from .config import Config, ConfigError, config_from_dict, load_config
from .client import MisskeyClient, build_reply_payload, reply_visibility
from .stream import (
    CredentialUnavailableError,
    Listener,
    backoff_delay,
    event_key,
    normalize_event,
)

__all__ = [
    "__version__",
    "Config",
    "ConfigError",
    "config_from_dict",
    "load_config",
    "MisskeyClient",
    "build_reply_payload",
    "reply_visibility",
    "CredentialUnavailableError",
    "Listener",
    "backoff_delay",
    "event_key",
    "normalize_event",
]
