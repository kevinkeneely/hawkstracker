#!/usr/bin/env bash
# Phase 2 backfill: league-wide 2025-26 boxscores to R2, then regenerate
# the 30 per-team game log files with full-season data.
#
# Runtime: ~2-3 hours (fetch dominates; 1,300+ games × 6 box score types
# × 1s rate limit). The follow-up transform is ~1-2 min.
#
# Designed for `nohup` detached execution so closing the terminal doesn't
# kill the run. Progress goes to logs/phase2-backfill-2025-26.log.
#
# Idempotent: fetch_league_boxscores does a bulk list_blob_paths("boxscores/")
# at the start and skips games already on R2, so safe to re-run if interrupted.
# transform_team_game_logs is also idempotent (overwrites deterministically).

set -u
cd "$(dirname "$0")/.."

export HAWKSTRACKER_SEASON=2025-26

mkdir -p logs
START_TS=$(date -u +%Y-%m-%dT%H:%M:%SZ)
echo "=== Phase 2 backfill for 2025-26 — started $START_TS ==="
echo

# ---------------------------------------------------------------------------
# Step 1 — fetch all 2025-26 league boxscores to R2 (~2-3 hours)
# ---------------------------------------------------------------------------
echo "[1/2] fetch_league_boxscores — expect ~2-3 hours"
.venv/bin/python3 -m pipeline.fetch_league_boxscores
FETCH_EXIT=$?
echo "  fetch exit code: $FETCH_EXIT"
echo

if [ $FETCH_EXIT -ne 0 ]; then
  echo "WARN: fetch_league_boxscores exited non-zero. Some games may have"
  echo "failed. Proceeding to the transform step anyway — it will build with"
  echo "whatever R2 has. Re-run this script to retry the failed games."
  echo
fi

# ---------------------------------------------------------------------------
# Step 2 — regenerate per-team game logs with the newly-uploaded boxscores.
# Phase 1 only kept the Hawks file after trimming the sparse non-Hawks files;
# this run writes all 30 teams with full-season data.
# ---------------------------------------------------------------------------
echo "[2/2] transform_team_game_logs (~1-2 min)"
.venv/bin/python3 -m pipeline.transform_team_game_logs
echo

END_TS=$(date -u +%Y-%m-%dT%H:%M:%SZ)
echo "=== Phase 2 complete — ended $END_TS ==="
echo
echo "Verification:"
echo "  2025-26 team_game_logs files:"
ls app/public/team_game_logs/*-2025-26.json 2>/dev/null | wc -l | xargs -I{} echo "    {} files (should be 30)"
echo "  Sample: Hawks (should be 82+ games)"
.venv/bin/python3 -c "import json; d=json.load(open('app/public/team_game_logs/1610612737-2025-26.json')); print(f'    ATL: {len(d[\"team\"][\"games\"])} team games, {len(d[\"players\"])} players')"
echo "  Sample: Lakers (should also be 82+ now, vs 0 before Phase 2)"
.venv/bin/python3 -c "import json; d=json.load(open('app/public/team_game_logs/1610612747-2025-26.json')); print(f'    LAL: {len(d[\"team\"][\"games\"])} team games, {len(d[\"players\"])} players')" 2>&1 || echo "    LAL file missing — check fetch logs for failures"
