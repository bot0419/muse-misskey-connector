#!/usr/bin/env bash
# Misskey streaming listener health guard with programmatic self-repair.
# Polls the systemd service and the listener status file. When the service
# is missing/inactive (e.g. a VM replacement wiped /etc/systemd/system) or
# the stream is stuck non-connected, it reinstalls/restarts the service
# itself via ensure-stream-service.sh and stays silent on success. The
# agent is woken only when repeated repair attempts fail. State (repair
# attempts) lives under ~/hooks/state/, which survives VM replacements.
set -euo pipefail
source "$HATCH_HOOK_RUNTIME"

STATUS="/home/hatch/workspace/goals/misskey-connection-for-tw/hidden_files/stream-status.json"
ENSURE="/home/hatch/workspace/custom-connectors/custom.misskey-youtw/bin/ensure-stream-service.sh"
STATE_FILE="/home/hatch/hooks/state/misskey-stream-health.state"
mkdir -p "$(dirname "$STATE_FILE")"

attempts=0
last_repair=0
if [[ -s "$STATE_FILE" ]]; then
  attempts=$(jq -r '.attempts // 0' "$STATE_FILE" 2>/dev/null || echo 0)
  last_repair=$(jq -r '.lastRepair // 0' "$STATE_FILE" 2>/dev/null || echo 0)
fi

save_state() {
  if [[ "${HATCH_HOOK_DRY_RUN:-0}" != "1" ]]; then
    jq -n --argjson a "$attempts" --argjson t "$last_repair" \
      '{attempts: $a, lastRepair: $t}' > "$STATE_FILE"
  fi
}

check_health() {
  service_state=$(systemctl is-active misskey-stream.service 2>/dev/null || echo "unknown")
  stream_state="missing"
  status_age=999999
  if [[ -s "$STATUS" ]]; then
    stream_state=$(jq -r '.state // "missing"' "$STATUS")
    updated=$(jq -r '.updatedAt // empty' "$STATUS")
    if [[ -n "$updated" ]]; then
      updated_epoch=$(date -d "$updated" +%s 2>/dev/null || echo 0)
      status_age=$(( $(date +%s) - updated_epoch ))
    fi
  fi
}

check_health
payload=$(jq -n --arg svc "$service_state" --arg st "$stream_state" \
  --argjson age "$status_age" --argjson att "$attempts" \
  '{service: $svc, streamState: $st, statusAgeSeconds: $age, repairAttempts: $att}')
log "stream health check" "$payload"

needs_repair=0
stuck_connected=0
if [[ "$service_state" != "active" ]]; then
  needs_repair=1
elif [[ "$stream_state" != "connected" && "$status_age" -gt 300 ]]; then
  needs_repair=1
  stuck_connected=1
fi

if [[ "$needs_repair" -eq 0 ]]; then
  if [[ "$attempts" -ne 0 ]]; then
    attempts=0
    save_state
  fi
  silent "stream healthy" "$payload"
  exit 0
fi

now_epoch=$(date +%s)
if [[ "${HATCH_HOOK_DRY_RUN:-0}" == "1" ]]; then
  log "dry-run: would auto-repair" "$payload"
  silent "dry-run: repair skipped" "$payload"
  exit 0
fi

if [[ "$attempts" -ge 3 && $((now_epoch - last_repair)) -lt 1800 ]]; then
  wake "Misskey stream auto-repair failed repeatedly" "$payload"
  exit 0
fi

# Programmatic repair: reinstall/start when inactive; restart when the
# process is alive but the stream is stuck non-connected.
repair_out=""
if [[ "$stuck_connected" -eq 1 ]]; then
  repair_out=$(systemctl restart misskey-stream.service 2>&1 || true)
else
  repair_out=$(bash "$ENSURE" 2>&1 || true)
fi
attempts=$((attempts + 1))
last_repair=$now_epoch
save_state
log "auto-repair attempted" "$(jq -n --arg out "$repair_out" --argjson att "$attempts" '{output: $out, attempt: $att}')"

sleep 5
check_health
payload=$(jq -n --arg svc "$service_state" --arg st "$stream_state" \
  --argjson age "$status_age" --argjson att "$attempts" \
  '{service: $svc, streamState: $st, statusAgeSeconds: $age, repairAttempts: $att}')

if [[ "$service_state" == "active" && "$stream_state" == "connected" ]]; then
  attempts=0
  save_state
  silent "stream auto-repaired" "$payload"
  exit 0
fi

if [[ "$attempts" -ge 3 ]]; then
  wake "Misskey stream auto-repair failed repeatedly" "$payload"
  exit 0
fi

silent "auto-repair attempted; will recheck next poll" "$payload"
