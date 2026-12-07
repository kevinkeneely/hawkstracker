#!/usr/bin/env bash
# One-shot overnight runner for the 2025-26 shots backfill.
# Writes log to /tmp/shots-backfill-2025-26.log
# Prevents Mac sleep via caffeinate -i (invoked separately when launching)
set -u
cd "$(dirname "$0")/.."
export HAWKSTRACKER_SEASON=2025-26
export PYTHONPATH=.
echo "[runner] Starting at $(date)"
echo "[runner] HAWKSTRACKER_SEASON=$HAWKSTRACKER_SEASON"
echo "[runner] cwd=$(pwd)"
.venv/bin/python3 scripts/backfill-shots-2025-26.py
BACKFILL_EXIT=$?
echo "[runner] Backfill exit code: $BACKFILL_EXIT"
if [ $BACKFILL_EXIT -eq 0 ]; then
  echo "[runner] Running transform_shots..."
  .venv/bin/python3 -m pipeline.transform_shots
  echo "[runner] Transform exit code: $?"
fi
echo "[runner] Done at $(date)"
