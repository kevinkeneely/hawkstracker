"""
Fetch play-by-play v3 for every played game in the league and upload
each to Cloudflare R2 at a predictable path.

Reads:  app/public/league_schedule-<SEASON>.json  (all 30 teams' games)
Writes: R2 at pbp/<SEASON>/<game_id>.json

Namespaced by season (not flat like boxscores/) so historical seasons
have folder-level housekeeping — listing all 2025-26 PBP files is one
prefix scan.

Idempotent: bulk-lists existing blobs under pbp/<SEASON>/ once, then
set-membership-skips each game. Final-status games never change, so a
single successful upload is permanent. One-off backfill for 2026-27 is
~400 played games × 1.0s sleep ≈ 7 min. Daily runs after backfill only
hit NBA.com for newly-completed games.

Exhibition / preseason games excluded by filtering the league schedule
to only the 30 real NBA team buckets (same NBA_TEAM_IDS logic as
fetch_league_boxscores.py).

Error handling: a single game failure does not kill the run. Failures
are counted and reported at the end; the script exits non-zero if any
failed so the launchd cron (daily-refresh.sh) surfaces it.

Must run AFTER whichever step produces app/public/league_schedule-*.json
(the daily-refresh.sh order is already right — same slot as
fetch_league_boxscores).

Phase 1 of claude/pbp-pipeline-plan.md — see that doc for the full
multi-session arc this fetcher opens up (per-quarter / lineup / clutch
/ event-sequence analytics on top of the raw events this stores).
"""
import argparse
import json
import time
from pathlib import Path

from nba_api.stats.endpoints import playbyplayv3

from pipeline.fetch import TIMEOUT, fetch_with_retries
from pipeline.config import SEASON
from pipeline.blob_storage import upload_json, list_blob_paths

# LEAGUE_SCHEDULE_PATH and the R2 prefix are now computed inside run()
# from the --season argument (default: pipeline.config.SEASON).
SLEEP_BETWEEN_CALLS = 1.0

# The 30 real NBA team IDs (standard NBA.com encoding). Keys in the
# league schedule's schedules_by_team dict are strings, so we store
# these as strings. The schedule also contains preseason / exhibition
# buckets (e.g. London Lions, team_id 50015) that we exclude.
NBA_TEAM_IDS = frozenset(str(tid) for tid in range(1610612737, 1610612767))

# end_period=14 (not 10) covers regulation + up to 10 OT periods. The
# nba_api library's default is 0-14; we match it to be safe against
# games that go 5+ OT (rare but on record).
END_PERIOD = 14


def fetch_one(game_id: str) -> dict:
    """Fetch PBP v3 for one game. Returns the full response dict."""
    endpoint = fetch_with_retries(
        playbyplayv3.PlayByPlayV3,
        game_id=game_id,
        start_period=0,
        end_period=END_PERIOD,
        timeout=TIMEOUT,
    )
    return json.loads(endpoint.get_json())


def collect_played_games(schedule: dict) -> list[dict]:
    """Same pattern as fetch_league_boxscores: dedupe by game_id
    across home + away team buckets, keep only Final games from the
    30 real NBA team buckets."""
    seen = set()
    out = []
    for team_id, team_info in schedule.get("schedules_by_team", {}).items():
        if team_id not in NBA_TEAM_IDS:
            continue  # skip exhibition / preseason buckets
        for g in team_info.get("games", []):
            gid = g.get("game_id")
            if gid and gid not in seen and g.get("status_code") == 3:
                # Skip preseason (001) and All-Star (003); keep regular
                # season (002), playoffs (004), play-in (005). Matches
                # pbp_events.collect_played_games.
                season_prefix = gid[:3] if len(gid) >= 3 else ""
                if season_prefix not in ("002", "004", "005"):
                    continue
                seen.add(gid)
                out.append(g)
    return out


def run(season: str = SEASON, limit: int | None = None):
    """Fetch PBP v3 for all played games in `season` and upload to R2.

    Idempotent: bulk-lists existing blobs under pbp/<season>/ once and
    skips games already present. `limit` caps how many NEW games are
    fetched this run (useful for pre-flight smoke tests — does not count
    skipped-already-uploaded games against the limit).
    """
    schedule_path = Path(f"app/public/league_schedule-{season}.json")
    if not schedule_path.exists():
        raise FileNotFoundError(
            f"{schedule_path} missing - the league schedule fetch "
            f"must run first (fetch_schedule.py / transform_league_schedule.py)."
        )
    schedule = json.loads(schedule_path.read_text())
    played = collect_played_games(schedule)
    print(f"[league-pbp] season={season}: {len(played)} unique played games (30 real teams)")

    # Bulk listing: one paginated query returns every existing blob under
    # the prefix, then set membership locally (no per-blob HEAD requests).
    prefix = f"pbp/{season}/"
    print(f"[league-pbp] listing existing blobs under {prefix} ...")
    existing = list_blob_paths(prefix)
    print(f"[league-pbp] {len(existing)} PBP files already uploaded")

    uploaded = 0
    skipped = 0
    failed = 0

    for i, game in enumerate(played, 1):
        gid = game["game_id"]
        path = f"{prefix}{gid}.json"
        if path in existing:
            skipped += 1
            continue

        if limit is not None and uploaded >= limit:
            print(f"[league-pbp] --limit {limit} reached; stopping early "
                  f"(skipped={skipped} already-uploaded, {len(played) - i + 1 - (uploaded if False else 0)} remaining to check)")
            break

        print(f"[league-pbp] ({i}/{len(played)}) {gid}")
        try:
            data = fetch_one(gid)
            upload_json(path, data)
            uploaded += 1
            time.sleep(SLEEP_BETWEEN_CALLS)
        except Exception as e:
            print(f"[league-pbp]   FAILED: {e}")
            failed += 1
            # keep going - one bad game should not stall the batch

    print(
        f"[league-pbp] done - "
        f"uploaded={uploaded} skipped={skipped} failed={failed}"
    )
    if failed > 0:
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch NBA PBP v3 for a season and upload to R2.")
    parser.add_argument(
        "--season",
        default=SEASON,
        metavar="YYYY-YY",
        help=f"Season to fetch (default: {SEASON} from pipeline.config).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        metavar="N",
        help="Cap NEW uploads this run (does not count already-uploaded skips). "
             "Useful for pre-flight: --limit 2 uploads at most 2 games.",
    )
    args = parser.parse_args()
    run(season=args.season, limit=args.limit)
