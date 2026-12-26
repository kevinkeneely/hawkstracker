"""
Fetch NBA.com's live scoreboard JSON and upload it to R2.

Called every 60 seconds by scripts/live-scoreboard-poll.sh (via launchd)
during game-window hours. The frontend's useLiveScoreboard hook reads
the uploaded file to overlay live scores + status onto Tonight's Games.

Why this script exists:
  cdn.nba.com returns 403 to Vercel's IP ranges, so the browser can't
  hit it directly (CORS) and a Vercel serverless proxy also gets 403.
  Kevin's Mac IP works fine (same IP the daily pipeline uses), so we
  fetch from here and write to R2 — the browser then reads from R2,
  which serves with the CORS headers it needs.

Uploads to:
  https://pub-1576a7e81e164bd5bf0379f1754125c8.r2.dev/live/scoreboard.json
"""
import ssl
import sys
import urllib.request

import certifi

from pipeline.blob_storage import upload_json

# macOS Python 3.14 from python.org doesn't trust the system cert store,
# so urllib.request.urlopen fails with CERTIFICATE_VERIFY_FAILED. Point
# SSL at certifi's bundled Mozilla cert store (boto3 already pulls in
# certifi, so this adds no new dependency).
SSL_CTX = ssl.create_default_context(cafile=certifi.where())

NBA_URL = (
    "https://cdn.nba.com/static/json/liveData/scoreboard/"
    "todaysScoreboard_00.json"
)

# A plain browser-like User-Agent — cdn.nba.com is a public CDN and
# accepts any reasonable UA from a residential IP like Kevin's Mac.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/145.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}

R2_PATH = "live/scoreboard.json"


def main() -> int:
    req = urllib.request.Request(NBA_URL, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=10, context=SSL_CTX) as resp:
            raw = resp.read()
    except Exception as e:
        print(f"[live-scoreboard] fetch failed: {e}", file=sys.stderr)
        return 1

    # Minimal validation: must parse as JSON with a scoreboard.games key.
    # On bad days (NBA holiday scoreboard oddities, etc.) we'd rather
    # keep the last good upload than overwrite it with garbage.
    try:
        import json
        data = json.loads(raw)
        _ = data["scoreboard"]["games"]
    except (ValueError, KeyError, TypeError) as e:
        print(f"[live-scoreboard] malformed response, skipping upload: {e}",
              file=sys.stderr)
        return 1

    url = upload_json(R2_PATH, data)
    print(f"[live-scoreboard] uploaded {len(data['scoreboard']['games'])} "
          f"games to {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
