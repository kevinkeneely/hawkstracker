"""
Fetch all 5 box score types for every played game in the league and
upload each to Vercel Blob at a predictable path.

Reads:  app/public/league_schedule-<SEASON>.json  (all 30 teams' games)
Writes: Vercel Blob at boxscores/<gid>[-<type>].json

Box score paths (matches the layout of existing app/public/boxscores/):
    traditional   -> boxscores/<gid>.json              (no suffix)
    advanced      -> boxscores/<gid>-advanced.json
    hustle        -> boxscores/<gid>-hustle.json
    player-track  -> boxscores/<gid>-player-track.json
    scoring       -> boxscores/<gid>-scoring.json

Idempotent: HEADs Blob before each fetch and skips if the file already
exists. Final-status games never change, so a single successful upload
is permanent. One-off backfill: ~392 played games x 5 types = ~1,960
NBA API calls (~33 min at 1s sleep each). Daily runs after backfill
only hit NBA.com for newly-completed games.

Exhibition / preseason games excluded by filtering the league schedule
to only the 30 real NBA team buckets (NBA_TEAM_IDS below).

Error handling: a single game-type failure does not kill the run.
Failures are counted and reported at the end; the script exits non-zero
if any failed so the launchd cron (daily-refresh.sh) surfaces it.

Must run AFTER whichever step produces app/public/league_schedule-*.json
(currently fetch_schedule + friends; the daily-refresh.sh order is
already right).

REPLACES the 5 Hawks-only fetch_boxscore*.py scripts in the cron chain.
The old scripts remain in the repo as rollback safety for ~1 week.
"""
import argparse
import json
import time
from datetime import date, timedelta
from pathlib import Path

from nba_api.stats.endpoints import (
    boxscoretraditionalv2,
    boxscoreadvancedv3,
    boxscorehustlev2,
    boxscoreplayertrackv3,
    boxscorescoringv3,
    boxscoredefensivev2,
    boxscoresummaryv3,
)

from pipeline.fetch import TIMEOUT, fetch_with_retries
from pipeline.config import SEASON
from pipeline.blob_storage import upload_json, list_blob_paths

# LEAGUE_SCHEDULE_PATH and which box types to fetch are now computed
# inside run() from --season and --types arguments (defaults: config.SEASON
# and all 7 types).
SLEEP_BETWEEN_CALLS = 1.0

# The 30 real NBA team IDs (standard NBA.com encoding). Keys in the
# league schedule's schedules_by_team dict are strings, so we store
# these as strings. The schedule also contains a 31st "exhibition"
# bucket (e.g. team_id 50015) that we exclude.
NBA_TEAM_IDS = frozenset(str(tid) for tid in range(1610612737, 1610612767))

# NBA.com's tracking + defensive endpoints have a 24-72h processing lag
# after a game ends — they return empty/null for too-recent games, which
# crashes the nba_api parser with "'NoneType' object has no attribute 'get'".
# We now skip these two for games < 72h old and let the next day's run
# pick them up naturally. The blob-storage skip check means a game that
# does eventually get tracking data will backfill on a later run.
LAG_AFFECTED_SUFFIXES = frozenset({"-player-track", "-defensive"})
LAG_HOURS = 72

# (path_suffix, endpoint_class). Empty suffix = traditional.
BOX_TYPES = [
    ("",              boxscoretraditionalv2.BoxScoreTraditionalV2),
    ("-advanced",     boxscoreadvancedv3.BoxScoreAdvancedV3),
    ("-hustle",       boxscorehustlev2.BoxScoreHustleV2),
    ("-player-track", boxscoreplayertrackv3.BoxScorePlayerTrackV3),
    ("-scoring",      boxscorescoringv3.BoxScoreScoringV3),
    ("-defensive",    boxscoredefensivev2.BoxScoreDefensiveV2),
    # Added Dec 22, 2026 for GameRecap panel (period-by-period scoring)
    # on completed-game BoxScorePage. V3 summary endpoint has
    # homeTeam/awayTeam.periods[] with {period, periodType, score}.
    ("-summary",      boxscoresummaryv3.BoxScoreSummaryV3),
]


def fetch_one(endpoint_cls, game_id: str) -> dict:
    """Fetch one box score type for one game.

    The traditional v2 endpoint takes extra range/period args (same as
    pipeline/fetch_boxscores.py). All v3 endpoints take only game_id.
    """
    if endpoint_cls is boxscoretraditionalv2.BoxScoreTraditionalV2:
        endpoint = fetch_with_retries(
            endpoint_cls,
            game_id=game_id,
            start_period=1, end_period=10,
            start_range=0, end_range=55800, range_type=2,
            timeout=TIMEOUT,
        )
    else:
        endpoint = fetch_with_retries(
            endpoint_cls, game_id=game_id, timeout=TIMEOUT,
        )
    return json.loads(endpoint.get_json())


def is_lag_affected_and_too_recent(suffix: str, game_date_str: str) -> bool:
    """True when this endpoint is one NBA takes a while to populate AND the
    game is recent enough that the data likely isn't ready yet. Pre-empts
    the fetch and keeps the daily log clean."""
    if suffix not in LAG_AFFECTED_SUFFIXES:
        return False
    if not game_date_str:
        return False
    try:
        g_date = date.fromisoformat(game_date_str)
    except (ValueError, TypeError):
        return False
    # Age in days — treat the schedule date as the game's calendar day.
    # <3 days old = within the 72h lag window. 3+ days = should be ready.
    age_days = (date.today() - g_date).days
    return age_days < 3


def collect_played_games(schedule: dict) -> list[dict]:
    """
    league_schedule has each game once per team bucket (home + away),
    so de-dupe by game_id. Keep only:
      - games from the 30 real NBA team buckets (NBA_TEAM_IDS)
      - Final games (status_code == 3)
    """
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


def run(season: str = SEASON, types: list[str] | None = None):
    """Fetch and upload league-wide box scores for `season`.

    Args:
        season: e.g. "2024-25". Defaults to config.SEASON (today's cron).
        types: list of box-type SUFFIX strings to fetch. Empty string "" means
            traditional (no suffix). Default (None) = every type in BOX_TYPES.
            Use the CLI --types flag to restrict a backfill run (e.g. just
            "traditional" to fix a broken box-score view without the full
            4-hour per-season backfill).
    """
    schedule_path = Path(f"app/public/league_schedule-{season}.json")
    if not schedule_path.exists():
        raise FileNotFoundError(
            f"{schedule_path} missing - the league schedule fetch "
            f"must run first (fetch_schedule.py / transform_league_schedule.py)."
        )

    # Filter BOX_TYPES by --types if given
    if types is None:
        box_types = BOX_TYPES
    else:
        requested = set(types)
        box_types = [(s, cls) for s, cls in BOX_TYPES if (s[1:] if s else "traditional") in requested]
        if not box_types:
            raise ValueError(f"--types {types} matched none of {[s[1:] if s else 'traditional' for s, _ in BOX_TYPES]}")

    schedule = json.loads(schedule_path.read_text())
    played = collect_played_games(schedule)
    print(f"[league-boxscores] season={season}, {len(played)} unique played games (30 real teams), "
          f"{len(box_types)} of {len(BOX_TYPES)} box types: "
          f"{[s[1:] if s else 'traditional' for s, _ in box_types]}")

    # One bulk listing instead of per-blob HEAD checks: Vercel rate-limits
    # around 2k+ sequential HEAD requests, which the daily cron hits on
    # its idempotent skip pass. One paginated query returns every existing
    # blob under the prefix, and we do set membership locally after that.
    print("[league-boxscores] listing existing blobs under boxscores/ ...")
    existing = list_blob_paths("boxscores/")
    print(f"[league-boxscores] {len(existing)} blobs already uploaded")

    uploaded = 0
    skipped = 0
    failed = 0
    deferred = 0  # waiting on NBA to populate the endpoint (tracking lag)

    for i, game in enumerate(played, 1):
        gid = game["game_id"]
        game_date = game.get("date")
        for suffix, endpoint_cls in box_types:
            path = f"boxscores/{gid}{suffix}.json"
            if path in existing:
                skipped += 1
                continue
            # Skip tracking/defensive for games < 72h old — they're not
            # populated yet and would just crash nba_api's parser. The
            # next run that lands past the 72h window will pick them up.
            if is_lag_affected_and_too_recent(suffix, game_date):
                deferred += 1
                continue

            label = suffix[1:] if suffix else "traditional"
            print(f"[league-boxscores] ({i}/{len(played)}) {gid} {label}")
            try:
                data = fetch_one(endpoint_cls, gid)
                upload_json(path, data)
                # Dec 28, 2026: also write a local copy to app/public/ so
                # transforms like build_player_games.py can read box scores
                # directly off disk instead of pulling from Blob at build
                # time. One-line side-effect; Blob stays the authoritative
                # store for the frontend. See the matching backfill at
                # scripts/backfill_boxscores_from_blob.py for the historical
                # catch-up pull.
                local_path = Path("app/public") / path
                local_path.parent.mkdir(parents=True, exist_ok=True)
                local_path.write_text(json.dumps(data))
                uploaded += 1
                time.sleep(SLEEP_BETWEEN_CALLS)
            except Exception as e:
                # NBA.com returning empty/null for a not-yet-populated game
                # crashes nba_api's parser with exactly this message. The
                # existing LAG_AFFECTED_SUFFIXES + is_lag_affected_and_too_recent
                # handles it proactively for -player-track and -defensive, but
                # -hustle (and rarely other types on very-recent late-night
                # games) can hit the same pattern without being in that list.
                # Classify as deferred (will retry next cron) rather than
                # failed so a single late West Coast game doesn't tag the
                # whole daily-refresh commit as [partial]. Flagged Jan 1 2027
                # AM cron — game 0022600483 hustle not yet populated.
                if "'NoneType' object has no attribute 'get'" in str(e):
                    print(f"[league-boxscores]   DEFERRED {label}: NBA data not yet populated (will retry next cron)")
                    deferred += 1
                else:
                    print(f"[league-boxscores]   FAILED {label}: {e}")
                    failed += 1
                # keep going - one bad game-type should not stall the batch

    print(
        f"[league-boxscores] done - "
        f"uploaded={uploaded} skipped={skipped} "
        f"deferred={deferred} failed={failed}"
    )
    if failed > 0:
        raise SystemExit(1)


if __name__ == "__main__":
    all_type_labels = [s[1:] if s else "traditional" for s, _ in BOX_TYPES]
    parser = argparse.ArgumentParser(description="Fetch NBA box scores for a season and upload to R2.")
    parser.add_argument(
        "--season",
        default=SEASON,
        metavar="YYYY-YY",
        help=f"Season to fetch (default: {SEASON} from pipeline.config).",
    )
    parser.add_argument(
        "--types",
        nargs="+",
        default=None,
        metavar="TYPE",
        choices=all_type_labels,
        help=f"Which box types to fetch. Choices: {all_type_labels}. "
             f"Default: all. Use 'traditional' alone to fix a broken "
             f"box-score view without the full 4-hour per-season backfill.",
    )
    args = parser.parse_args()
    run(season=args.season, types=args.types)
