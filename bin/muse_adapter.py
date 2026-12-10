"""Muse adapter: binds misskey_core to Muse's credential runtime.

This is the only module that knows about Muse specifics:
``dynamic_credentials`` surrogates (the real Misskey token never appears
in code, arguments, or output) and the egress proxy settings the Muse
runtime publishes in /etc/environment for systemd services.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_DIR))
sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")

from dynamic_credentials import (  # noqa: E402
    DynamicCredentialError,
    add_surrogate_to_request,
    dynamic_credential_entry,
    read_json_response,
)

from misskey_core import CredentialUnavailableError, MisskeyClient, load_config  # noqa: E402

CONFIG_ENV = "MISSKEY_CONNECTOR_CONFIG"


def resolve_config_path(explicit: str | None = None) -> Path:
    """Config path from --config, the environment, or ./config.json."""
    if explicit:
        return Path(explicit).expanduser()
    from_env = os.environ.get(CONFIG_ENV)
    if from_env:
        return Path(from_env).expanduser()
    return REPO_DIR / "config.json"


def load_connector_config(explicit: str | None = None):
    config = load_config(resolve_config_path(explicit))
    # Compatibility: the original listener honored MISSKEY_STREAM_STATE_DIR.
    state_override = os.environ.get("MISSKEY_STREAM_STATE_DIR")
    if state_override:
        config.state_dir = Path(state_override).expanduser()
    return config


class MuseAuthProvider:
    """Attach the Muse credential surrogate to an HTTP request."""

    def apply(self, request, credential_id: str, host: str) -> None:
        add_surrogate_to_request(request, credential_id, allowed_hosts=[host])


def build_client(config) -> MisskeyClient:
    return MisskeyClient(
        config, MuseAuthProvider(), response_reader=read_json_response
    )


def make_stream_url_provider(config):
    """Return a callable producing the authenticated streaming URL.

    Misskey streaming reads the token from the ``i`` query parameter at
    handshake time, so the streaming credential uses query_param
    placement. Only the surrogate is handled here; Muse swaps in the
    real token on the approved egress request. The URL (which contains
    the surrogate) must never be logged.
    """

    def provide() -> str:
        try:
            entry = dynamic_credential_entry(config.stream_credential)
        except DynamicCredentialError as exc:
            raise CredentialUnavailableError(str(exc)) from exc
        surrogate = str(entry["surrogate"]).strip()
        return f"wss://{config.host}/streaming?i={surrogate}"

    return provide


def make_identity_fetcher(config):
    client = build_client(config)

    def fetch():
        return client.me()

    return fetch


def load_websockets():
    """Import websockets, preferring a vendored copy under pylibs/."""
    pylibs = REPO_DIR / "pylibs"
    if pylibs.is_dir():
        sys.path.insert(0, str(pylibs))
    import websockets

    return websockets


def ensure_proxy_env() -> None:
    """Make the egress proxy and CA settings visible to the WS client.

    Tool processes inherit these from their environment, but systemd
    services start with a minimal environment. The runtime publishes
    them in /etc/environment; read that file at startup instead of
    storing values in the unit file.
    """
    if os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY"):
        return
    wanted = {
        "http_proxy", "https_proxy", "all_proxy", "no_proxy",
        "ssl_cert_file", "ssl_cert_dir", "requests_ca_bundle",
        "curl_ca_bundle", "aws_ca_bundle", "node_extra_ca_certs",
        "git_ssl_cainfo",
    }
    try:
        for line in Path("/etc/environment").read_text(encoding="utf-8").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and key.lower() in wanted:
                os.environ.setdefault(key, value.strip().strip('"'))
    except OSError as exc:
        print(f"proxy discovery failed: {exc}", flush=True)
