#!/bin/bash
# silence_alert.sh — create a real Alertmanager silence (Ch 6 Bigtable
# analogue: temporarily backing off on alerts to give the team room).
# Usage: silence_alert.sh <alertname> [hours]  (default 2h)
set -u
ALERT="${1:?usage: silence_alert.sh <alertname> [hours]}"
HOURS="${2:-2}"
HOURS="${HOURS%h}"  # accept "2" or "2h"
START=$(date -u +%Y-%m-%dT%H:%M:%SZ)
END=$(date -u -d "+$HOURS hours" +%Y-%m-%dT%H:%M:%SZ)
curl -s --max-time 5 -X POST http://127.0.0.1:9093/api/v2/silences \
  -H 'Content-Type: application/json' \
  -d "{\"matchers\":[{\"name\":\"alertname\",\"value\":\"$ALERT\",\"isRegex\":false}],\"startsAt\":\"$START\",\"endsAt\":\"$END\",\"createdBy\":\"demo (Ch6 Bigtable analogue)\",\"comment\":\"Breathing room while the team fixes the real problem\"}"
echo
