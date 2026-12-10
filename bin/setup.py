#!/usr/bin/env python3
"""Guided setup for the Muse Misskey connector.

Generates config.json and the systemd unit for one Misskey instance and
bot account, prints the Misskey token scopes to create and the two Muse
credential registrations to perform, and verifies the connection when
the credentials are already registered.

This script never asks for, reads, or prints raw tokens. Tokens are
issued in Misskey Web (Settings, then API) and entered only through
Muse's secure credential flow.

Usage:
  setup.py --host misskey.example.com --username mybot \
           --owner-user-id <misskey-user-id> [--slug example] \
           [--config PATH] [--unit-output PATH] [--force] [--skip-verify]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

REPO_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_DIR))

from misskey_core import ConfigError, config_from_dict  # noqa: E402

REQUIRED_SCOPES = [
    "read:account",
    "read:notifications",
    "write:notes",
    "write:reactions",
    "read:drive",
    "write:drive",
]
OPTIONAL_SCOPES = ["read:chat", "write:chat"]


def derive_slug(host: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", host.lower()).strip("-")
    # Drop common leading labels so misskey.example.com -> example.
    parts = slug.split("-")
    if len(parts) > 1 and parts[0] in ("misskey", "www", "api"):
        parts = parts[1:]
    return "-".join(parts) or "misskey"


def build_config_dict(host: str, username: str, owner_user_id: str, slug: str) -> dict:
    return {
        "instance": {"host": host},
        "account": {"username": username},
        "owner": {"user_id": owner_user_id},
        "credentials": {
            "http": f"custom.misskey-{slug}",
            "stream": f"custom.misskey-{slug}-stream",
        },
        "paths": {"state_dir": "./state"},
        "behavior": {"direct_reply_owner": True, "reply_language": "en"},
        "emoji": {
            "enabled": True,
            "cache_ttl_hours": 24,
            "max_catalog": 120,
            "favorites": [],
        },
    }


def render_unit(config, config_path: Path) -> str:
    template = (REPO_DIR / "systemd" / "misskey-stream.service.template").read_text(
        encoding="utf-8"
    )
    return (
        template.replace("{{PYTHON}}", sys.executable or "/usr/bin/python3")
        .replace("{{REPO_DIR}}", str(REPO_DIR))
        .replace("{{CONFIG_PATH}}", str(config_path.resolve()))
        .replace("{{HOST}}", config.host)
        .replace("{{USERNAME}}", config.username)
    )


def websockets_available() -> bool:
    """Return True when the streaming dependency imports cleanly."""
    try:
        from muse_adapter import load_websockets

        load_websockets()
        return True
    except Exception:  # noqa: BLE001
        return False


def dependency_install_command() -> str:
    return (
        f"{sys.executable or 'python3'} -m pip install "
        f"--target {REPO_DIR / 'pylibs'} -r {REPO_DIR / 'requirements.txt'}"
    )


def print_next_steps(config, slug: str, config_path: Path, unit_path: Path) -> None:
    print("\n== 0. Install the streaming dependency ==")
    if websockets_available():
        print("websockets: available")
    else:
        print("websockets: missing. The streaming listener needs it.")
        print("Install it into the connector directory:")
        print(f"  {dependency_install_command()}")

    print("\n== 1. Create a Misskey API token ==")
    print(
        f"In Misskey Web on https://{config.host}, sign in as "
        f"@{config.username}, open Settings, then API, and generate a "
        "token with these permissions:"
    )
    for scope in REQUIRED_SCOPES:
        print(f"  - {scope}")
    print("Optional, only if the bot should answer 1-on-1 chat messages:")
    for scope in OPTIONAL_SCOPES:
        print(f"  - {scope}")
    print("Do not paste the token into chat or into any file.")

    print("\n== 2. Register the two Muse credentials ==")
    print(
        "Misskey's HTTP API and streaming handshake authenticate "
        "differently, so register the same token twice through Muse's "
        "secure credential flow (credentials.request_api_access):"
    )
    http_reg = {
        "provider": f"misskey-{slug}",
        "auth_scheme": "api_key",
        "placement": "bearer_header",
        "api_hosts": [config.host],
    }
    stream_reg = {
        "provider": f"misskey-{slug}-stream",
        "auth_scheme": "api_key",
        "placement": "query_param:i",
        "api_hosts": [config.host],
    }
    print(f"\nHTTP API credential ({config.http_credential}):")
    print(json.dumps(http_reg, indent=2))
    print(f"\nStreaming credential ({config.stream_credential}):")
    print(json.dumps(stream_reg, indent=2))

    print("\n== 3. Install the streaming service and hooks ==")
    print(f"Config written to: {config_path}")
    print(f"Rendered unit:     {unit_path}")
    print("Install and start the listener:")
    print(f"  bash {REPO_DIR}/bin/ensure-stream-service.sh")
    print("Register the two hook scripts with Muse hooks:")
    print(f"  {REPO_DIR}/hooks/misskey-stream-events.sh  (polls the event queue)")
    print(f"  {REPO_DIR}/hooks/misskey-stream-health.sh  (self-repairing health guard)")
    print(f"Both read paths.state_dir from {config_path}.")


async def _check_stream_handshake(config) -> str:
    from muse_adapter import load_websockets, make_stream_url_provider

    provider = make_stream_url_provider(config)
    url = provider()  # contains the surrogate; never printed
    websockets = load_websockets()
    async with websockets.connect(url, open_timeout=20, close_timeout=5):
        return "stream handshake ok (token accepted)"


def verify(config) -> None:
    print("\n== 4. Verification ==")
    try:
        from muse_adapter import build_client
    except Exception as exc:  # noqa: BLE001
        print(f"verification skipped: Muse credential runtime unavailable ({exc})")
        return

    try:
        me = build_client(config).me()
    except Exception as exc:  # noqa: BLE001
        print(f"verification skipped: HTTP check could not run ({type(exc).__name__}: {exc})")
        return
    if isinstance(me, dict) and me.get("id"):
        print(
            f"me ok: @{me.get('username')} (id {me.get('id')}, "
            f"isBot={me.get('isBot')}, onlineStatus={me.get('onlineStatus')})"
        )
        if me.get("username") != config.username:
            print(
                f"warning: config account.username is '{config.username}' "
                f"but the credential belongs to '@{me.get('username')}'"
            )
    else:
        print(f"me failed: {json.dumps(me, ensure_ascii=False)[:300]}")
        print("Register the credentials (step 2), then re-run setup with --force.")
        return

    try:
        print(asyncio.run(_check_stream_handshake(config)))
    except ModuleNotFoundError:
        print(
            "stream handshake skipped: the 'websockets' package is not "
            "installed for this Python. Install it with:"
        )
        print(f"  {dependency_install_command()}")
    except Exception as exc:  # noqa: BLE001
        print(f"stream handshake failed: {type(exc).__name__}: {exc}")
        print("Check the streaming credential registration (step 2).")


def main() -> int:
    parser = argparse.ArgumentParser(description="Set up the Muse Misskey connector")
    parser.add_argument("--host", required=True, help="Misskey instance host, e.g. misskey.example.com")
    parser.add_argument("--username", required=True, help="Bot account username (without @)")
    parser.add_argument("--owner-user-id", required=True, help="Misskey user id of the account owner")
    parser.add_argument("--slug", help="Credential slug (default: derived from host)")
    parser.add_argument("--config", default=str(REPO_DIR / "config.json"))
    parser.add_argument(
        "--unit-output", default=str(REPO_DIR / "systemd" / "misskey-stream.service")
    )
    parser.add_argument("--force", action="store_true", help="Overwrite existing config/unit")
    parser.add_argument("--skip-verify", action="store_true")
    args = parser.parse_args()

    slug = args.slug or derive_slug(args.host)
    config_path = Path(args.config).expanduser()
    unit_path = Path(args.unit_output).expanduser()

    for path in (config_path, unit_path):
        if path.exists() and not args.force:
            print(f"refusing to overwrite {path} (use --force)", file=sys.stderr)
            return 1

    config_dict = build_config_dict(args.host, args.username, args.owner_user_id, slug)
    try:
        config = config_from_dict(config_dict, base_dir=config_path.resolve().parent)
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        json.dumps(config_dict, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    config.state_dir.mkdir(parents=True, exist_ok=True)
    unit_path.parent.mkdir(parents=True, exist_ok=True)
    unit_path.write_text(render_unit(config, config_path), encoding="utf-8")

    print(f"Misskey connector setup for @{config.username}@{config.host}")
    print_next_steps(config, slug, config_path, unit_path)
    if not args.skip_verify:
        verify(config)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
