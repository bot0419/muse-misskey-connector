#!/usr/bin/env bash
# Wake the agent when the Misskey streaming listener has queued events
# that have not been processed yet. Read-only: it never writes state, so
# dry runs cannot consume detections.
set -euo pipefail
source "$HATCH_HOOK_RUNTIME"

QUEUE="/home/hatch/workspace/goals/misskey-connection-for-tw/hidden_files/stream-events.jsonl"
PROCESSED="/home/hatch/workspace/goals/misskey-connection-for-tw/hidden_files/stream-processed-keys.txt"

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
