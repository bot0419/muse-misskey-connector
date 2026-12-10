#!/usr/bin/env bash
# Idempotently render, install and start the Misskey streaming listener
# service. Safe to run repeatedly: it only acts when the rendered unit is
# missing, changed, or not active. Prints one status line; exit 0 when
# the service is active.
#
# Paths are derived from this script's location and the connector config
# (MISSKEY_CONNECTOR_CONFIG, or config.json next to the repository root).
# The unit name can be overridden with MISSKEY_STREAM_UNIT.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
CONFIG_PATH="${MISSKEY_CONNECTOR_CONFIG:-$REPO_DIR/config.json}"
TEMPLATE="$REPO_DIR/systemd/misskey-stream.service.template"
UNIT_NAME="${MISSKEY_STREAM_UNIT:-misskey-stream.service}"
UNIT_DST="/etc/systemd/system/$UNIT_NAME"
PYTHON_BIN="${MISSKEY_PYTHON:-$(command -v python3 || echo /usr/bin/python3)}"

if [[ ! -f "$CONFIG_PATH" ]]; then
  echo "config not found: $CONFIG_PATH" >&2
  exit 1
fi

# Read host/username for the unit description; never prints credentials.
read -r CFG_HOST CFG_USERNAME < <("$PYTHON_BIN" - "$CONFIG_PATH" <<'PYEOF'
import json, sys
with open(sys.argv[1], encoding="utf-8") as fh:
    cfg = json.load(fh)
print(cfg.get("instance", {}).get("host", ""), cfg.get("account", {}).get("username", ""))
PYEOF
)

RENDERED="$(mktemp)"
trap 'rm -f "$RENDERED"' EXIT
sed \
  -e "s|{{PYTHON}}|$PYTHON_BIN|g" \
  -e "s|{{REPO_DIR}}|$REPO_DIR|g" \
  -e "s|{{CONFIG_PATH}}|$CONFIG_PATH|g" \
  -e "s|{{HOST}}|$CFG_HOST|g" \
  -e "s|{{USERNAME}}|$CFG_USERNAME|g" \
  "$TEMPLATE" > "$RENDERED"

if ! cmp -s "$RENDERED" "$UNIT_DST" 2>/dev/null; then
  cp "$RENDERED" "$UNIT_DST"
  systemctl daemon-reload
  systemctl enable "$UNIT_NAME" >/dev/null 2>&1 || true
  echo "unit installed"
fi

if systemctl is-active --quiet "$UNIT_NAME"; then
  echo "active"
  exit 0
fi

systemctl start "$UNIT_NAME"
sleep 2
if systemctl is-active --quiet "$UNIT_NAME"; then
  echo "started"
  exit 0
fi

echo "failed to start; recent journal:" >&2
journalctl -u "$UNIT_NAME" -n 20 --no-pager >&2 || true
exit 1
