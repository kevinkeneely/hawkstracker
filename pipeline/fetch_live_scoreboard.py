"""
Fetch NBA.com's live scoreboard JSON and upload it to R2.

Called every 60 seconds by scripts/live-scoreboard-poll.sh (via launchd)
during game-window hours. The frontend's useLiveScoreboard hook reads
the uploaded file to overlay live scores + status onto Tonight's Games.

Why this script exists:
  cdn.nba.com returns 403 to Vercel's IP ranges, so the browser can't
  hit it directly (CORS) and a Vercel serverless proxy also gets 403.
  Kevin's Mac works fine when calling through the nba_api library
  (same library that powers the daily pipeline successfully), so we
  fetch from here and write to R2 — the browser then reads from R2,
  which serves with the CORS headers it needs.

Uses nba_api.live.nba.endpoints.scoreboard.ScoreBoard rather than a
plain urllib fetch because NBA appears to fingerprint non-library
clients and block them with 403 even from a residential Mac IP. The
nba_api library sets the TLS + header combination NBA accepts.

Uploads to:
  https://pub-1576a7e81e164bd5bf0379f1754125c8.r2.dev/live/scoreboard.json
"""
import sys

from nba_api.live.nba.endpoints import scoreboard

from pipeline.blob_storage import upload_json

R2_PATH = "live/scoreboard.json"


def main() -> int:
    try:
        sb = scoreboard.ScoreBoard()
        data = sb.get_dict()
    except Exception as e:
        print(f"[live-scoreboard] fetch failed: {e}", file=sys.stderr)
        return 1

    # Minimal validation: must have scoreboard.games. On bad days (NBA
    # holiday scoreboard oddities, etc.) we'd rather keep the last good
    # upload than overwrite it with garbage.
    try:
        games = data["scoreboard"]["games"]
    except (KeyError, TypeError) as e:
        print(f"[live-scoreboard] malformed response, skipping upload: {e}",
              file=sys.stderr)
        return 1

    url = upload_json(R2_PATH, data)
    print(f"[live-scoreboard] uploaded {len(games)} games to {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
