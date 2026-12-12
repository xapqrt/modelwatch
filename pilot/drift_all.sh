#!/bin/bash
# modelwatch drift loop: re-fingerprint every DB model, alert on model swaps.
# For hosts without crontab (instabox VMs): run under nohup, self-rescheduling.
#   nohup pilot/drift_all.sh >/dev/null 2>&1 &
# Cadence: all 5 DB models, 1 min apart, then sleep ~6h. Alerts (exit 1) append
# to results/ALERTS.log; config/infra errors (exit 2) append there too, so a
# broken key or a dead endpoint is never mistaken for a model swap.
cd "$(dirname "$0")/.." || exit 1          # repo root (drift.py lives in pilot/)
DB="$(pwd)/results/fingerprint_db.json"
LOG=results/drift_cron.log
ALERTS=results/ALERTS.log
touch "$LOG" "$ALERTS"
echo "$(date -u +%FT%TZ) drift loop started (pid $$), 5 models, ~6h cadence" >> "$LOG"
while true; do
  for key in ds glm subq ice beam; do
    out=$(python3 pilot/drift.py "$key" --db "$DB" 2>&1)
    rc=$?
    echo "$(date -u +%FT%TZ) $key rc=$rc $(echo "$out" | tail -1)" >> "$LOG"
    if [ $rc -eq 1 ]; then
      echo "$(date -u +%FT%TZ) DRIFT on $key :: $(echo "$out" | tail -3 | tr '\n' ' ')" >> "$ALERTS"
    elif [ $rc -ne 0 ]; then
      echo "$(date -u +%FT%TZ) ERROR on $key :: $(echo "$out" | tail -1)" >> "$ALERTS"
    fi
    sleep 60
  done
  sleep 21540
done
