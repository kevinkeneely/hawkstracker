#!/bin/bash
# Pre-tipoff snapshot poller — #22 Phase 3.
#
# Fires every 10 min via launchd (com.hawkstracker.pretipoff), 2:30pm–11pm ET.
# For each NBA game that tips in the next 30–40 min, writes a `pre_tipoff`
# snapshot via pipeline/snapshot_predictions.mjs --game-id <id>.
#
# Idempotent: the snapshot script itself skips duplicate pre_tipoff writes
# within 15 min, so overlapping polls don't produce duplicates.
#
# Hour-of-day window keeps us off the schedule outside tip-off hours. The
# launchd plist fires every 10 min 24/7; this early-exit is cheaper than
# cron-style StartCalendarInterval for a window.

set -u
cd "$(dirname "$0")/.."

# Window: 14 (2pm) through 23 (11pm) ET. Early exit outside it.
HOUR=$(TZ=America/New_York date +%H)
if (( 10#$HOUR < 14 || 10#$HOUR > 23 )); then
  exit 0
fi

SEASON="${HAWKSTRACKER_SEASON:-2026-27}"

# Latest raw schedule file (has gameDateTimeUTC — the public file only has
# free-text "7:00 pm ET" strings we can't arithmetic on).
RAW_SCHED=$(ls -t "data/raw/${SEASON}/schedule_"*.json 2>/dev/null | head -1)
if [[ -z "$RAW_SCHED" ]]; then
  echo "[pretipoff] no raw schedule file under data/raw/${SEASON}/" >&2
  exit 1
fi

# Python extracts game_ids tipping in the next 30–40 min window and
# echoes them one per line. 40 min gives a comfortable margin: a game
# that tips in 32 min gets snapped on this poll; if we missed it last
# poll (10 min ago, would've been 42 min out), this one catches it.
GAME_IDS=$(python3 -I - "$RAW_SCHED" <<'PYEOF'
import json, sys
from datetime import datetime, timezone, timedelta
raw = json.load(open(sys.argv[1]))
games = []
for date_entry in raw.get("leagueSchedule", {}).get("gameDates", []):
    for g in date_entry.get("games", []):
        if g.get("gameStatus") != 1:
            continue
        tip = g.get("gameDateTimeUTC")
        if not tip:
            continue
        try:
            dt = datetime.fromisoformat(tip.replace("Z", "+00:00"))
        except Exception:
            continue
        games.append((g["gameId"], dt))
now = datetime.now(timezone.utc)
lo = now + timedelta(minutes=30)
hi = now + timedelta(minutes=40)
for gid, dt in games:
    if lo <= dt <= hi:
        print(gid)
PYEOF
)

if [[ -z "$GAME_IDS" ]]; then
  # Quiet exit — most polls have no games in window.
  exit 0
fi

echo "[pretipoff] $(date '+%Y-%m-%d %H:%M %Z') — games in 30-40 min window:"
echo "$GAME_IDS" | while read -r GID; do
  [[ -z "$GID" ]] && continue
  echo "[pretipoff]   snapshotting $GID"
  node pipeline/snapshot_predictions.mjs --game-id "$GID" --kind pre_tipoff
done
