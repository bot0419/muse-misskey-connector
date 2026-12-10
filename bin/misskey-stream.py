#!/usr/bin/env python3
"""Misskey streaming listener entry point (Muse adapter).

Loads the connector config, binds Muse credential surrogates to the
core listener in misskey_core.stream, and runs it. See that module for
the listener design (main-channel subscription, raw-string "h" presence
heartbeat, exponential-backoff reconnection, JSONL event queue).

Usage:
  misskey-stream.py [--config PATH]

The config path comes from --config, the MISSKEY_CONNECTOR_CONFIG
environment variable, or config.json next to the repository root.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from muse_adapter import (  # noqa: E402
    ensure_proxy_env,
    load_connector_config,
    load_websockets,
    make_identity_fetcher,
    make_stream_url_provider,
)
from misskey_core import Listener  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Misskey streaming listener")
    parser.add_argument("--config")
    args = parser.parse_args()

    ensure_proxy_env()
    config = load_connector_config(args.config)
    listener = Listener(
        config,
        stream_url_provider=make_stream_url_provider(config),
        identity_fetcher=make_identity_fetcher(config),
        websockets_module=load_websockets(),
    )
    listener.run()


if __name__ == "__main__":
    main()
