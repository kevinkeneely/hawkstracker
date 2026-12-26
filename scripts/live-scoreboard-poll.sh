#!/bin/bash
# Live scoreboard poller — fires every 60s via launchd
# (com.hawkstracker.livescores), 1pm–1am ET.
#
# Window early-exit mirrors pretipoff-poll.sh: launchd fires 24/7 on a
# simple StartInterval; the script itself checks the hour and exits
# early outside game hours. Cheaper than StartCalendarInterval entries
# for every minute of the window.
#
# NBA tipoffs on game days typically start at 1pm ET (Christmas, some
# Saturdays) and run through overtime of a late Pacific-time game past
# midnight. 1pm–1am ET covers everything with margin on both sides.

set -u
cd "$(dirname "$0")/.."

HOUR=$(TZ=America/New_York date +%H)
# Keep active 13 (1pm) through 23 (11pm) AND 00 (midnight hour, for
# late Pacific-time overtimes). Exit outside that.
if (( 10#$HOUR < 13 && 10#$HOUR != 0 )); then
  exit 0
fi

# Match the PATH extension used by scripts/daily-refresh.sh so launchd's
# non-interactive context finds python3 + any Homebrew tools.
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

# Activate the project venv — blob_storage pulls in python-dotenv + boto3
# which only live in .venv, not system python. daily-refresh.sh does the
# same thing.
source .venv/bin/activate

exec python3 -m pipeline.fetch_live_scoreboard
