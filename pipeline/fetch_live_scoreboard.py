"""
Fetch NBA.com's live scoreboard JSON and upload it to R2.

Called every 60 seconds by scripts/live-scoreboard-poll.sh (via launchd)
during game-window hours. The frontend's useLiveScoreboard hook reads
the uploaded file to overlay live scores + status onto Tonight's Games.

Why this script exists:
  cdn.nba.com returns 403 to Vercel's IPs AND silently empties responses
  to residential IPs including Kevin's Mac (via nba_api.live.ScoreBoard).
  stats.nba.com is the host the daily pipeline already uses successfully
  via nba_api, so we use its scoreboardv3 endpoint instead. Lags by maybe
  30-60s vs the live cdn endpoint but still plenty fresh for a dashboard.

Uploads to:
  https://pub-1576a7e81e164bd5bf0379f1754125c8.r2.dev/live/scoreboard.json
"""
import sys
from datetime import datetime

from nba_api.stats.endpoints import scoreboardv3

from pipeline.blob_storage import upload_json

R2_PATH = "live/scoreboard.json"


def main() -> int:
    try:
        sb = scoreboardv3.ScoreboardV3(
            game_date=datetime.now().strftime("%Y-%m-%d"),
            league_id="00",
        )
        data = sb.get_dict()
    except Exception as e:
        print(f"[live-scoreboard] fetch failed: {e}", file=sys.stderr)
        return 1

    try:
        games = data["scoreboard"]["games"]
    except (KeyError, TypeError) as e:
        print(f"[live-scoreboard] malformed response, skipping upload: {e}",
              file=sys.stderr)
        return 1

    url = upload_json(R2_PATH, data)
    print(f"[live-scoreboard] uploaded {len(games)} games to {url}")

    # Helpful inline summary of the live games — makes the launchd log
    # readable when something goes sideways mid-game.
    for g in games:
        print(f"  {g.get('gameId')} {g.get('gameStatusText','').strip()} "
              f"{g.get('awayTeam',{}).get('teamTricode')} {g.get('awayTeam',{}).get('score',0)} "
              f"@ {g.get('homeTeam',{}).get('teamTricode')} {g.get('homeTeam',{}).get('score',0)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
