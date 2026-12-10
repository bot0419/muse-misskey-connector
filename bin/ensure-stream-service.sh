#!/usr/bin/env bash
# Idempotently install and start the Misskey streaming listener service.
# Safe to run repeatedly: it only acts when the unit is missing, changed,
# or not active. Prints one status line; exit 0 when the service is active.
set -euo pipefail

UNIT_SRC="/home/hatch/workspace/custom-connectors/custom.misskey-youtw/systemd/misskey-stream.service"
UNIT_DST="/etc/systemd/system/misskey-stream.service"

if ! cmp -s "$UNIT_SRC" "$UNIT_DST" 2>/dev/null; then
  cp "$UNIT_SRC" "$UNIT_DST"
  systemctl daemon-reload
  systemctl enable misskey-stream.service >/dev/null 2>&1 || true
  echo "unit installed"
fi

if systemctl is-active --quiet misskey-stream.service; then
  echo "active"
  exit 0
fi

systemctl start misskey-stream.service
sleep 2
if systemctl is-active --quiet misskey-stream.service; then
  echo "started"
  exit 0
fi

echo "failed to start; recent journal:" >&2
journalctl -u misskey-stream.service -n 20 --no-pager >&2 || true
exit 1
