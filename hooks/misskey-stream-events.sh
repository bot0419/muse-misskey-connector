#!/usr/bin/env bash
# Wake the agent when the Misskey streaming listener has queued events
# that have not been processed yet. Read-only: it never writes state, so
# dry runs cannot consume detections.
#
# The state directory comes from MISSKEY_STATE_DIR, or paths.state_dir in
# the connector config (MISSKEY_CONNECTOR_CONFIG, or config.json next to
# this script's repository root).
set -euo pipefail
# shellcheck disable=SC1090
source "$HATCH_HOOK_RUNTIME"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_PATH="${MISSKEY_CONNECTOR_CONFIG:-$SCRIPT_DIR/../config.json}"
STATE_DIR="${MISSKEY_STATE_DIR:-}"
if [[ -z "$STATE_DIR" && -f "$CONFIG_PATH" ]]; then
  STATE_DIR=$(jq -r '.paths.state_dir // "./state"' "$CONFIG_PATH")
  if [[ "$STATE_DIR" != /* ]]; then
    STATE_DIR="$(cd "$(dirname "$CONFIG_PATH")" && pwd)/$STATE_DIR"
  fi
fi
STATE_DIR="${STATE_DIR:-$HOME/.local/state/misskey-connector}"

QUEUE="$STATE_DIR/stream-events.jsonl"
PROCESSED="$STATE_DIR/stream-processed-keys.txt"

if [[ ! -s "$QUEUE" ]]; then
  silent "stream queue empty" '{}'
  exit 0
fi

pending_json=$(jq -s --rawfile processed "$PROCESSED" '
  ($processed | split("\n") | map(select(length > 0))) as $done
  | map(select(.key as $k | ($done | index($k)) == null))
  | {pending: length, keys: (map(.key) | .[0:20])}
' "$QUEUE")

pending=$(jq -r '.pending' <<<"$pending_json")
log "stream queue check" "$pending_json"

if [[ "$pending" -gt 0 ]]; then
  wake "Misskey stream events pending" "$pending_json"
else
  silent "all stream events processed" "$pending_json"
fi
