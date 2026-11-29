"""
Fetch league-wide per-player per-game box score rows for backtest scoring.

One NBA.com API call per season returns every player's game log across the
entire league (~6-25K rows depending on how far the season has progressed).
Written as the raw backbone of the Phase 7 league-wide backtest harness
described in claude/advanced-metrics-plan.md.

Modes
-----
Current season (default when run with no args, or SEASON matches
pipeline.config.SEASON): refetches every day into a dated snapshot so the
backtest replays against today's full set of completed games.

Past season (--season 2025-26): one-shot backfill. Writes to a fixed
filename under data/raw/historical/<season>/ and SKIPS the fetch if the
file already exists and is non-empty. Pass --force to override.

Usage
-----
    python3 -m pipeline.fetch_league_player_game_logs                     # current SEASON
    python3 -m pipeline.fetch_league_player_game_logs --season 2025-26   # one-shot past
    python3 -m pipeline.fetch_league_player_game_logs --force --season 2025-26
"""

import argparse
import json
from datetime import date
from pathlib import Path

from nba_api.stats.endpoints import leaguegamelog

from pipeline.config import SEASON
from pipeline.fetch import TIMEOUT, fetch_with_retries

HISTORICAL_DIR = Path("data/raw/historical")
CURRENT_DIR = Path("data/raw")


def _out_path(season: str) -> Path:
    """Where this season's raw fetch lands. Current season gets a dated
    snapshot so transform picks up the newest file; past seasons are
    frozen into one filename."""
    if season == SEASON:
        today = date.today().isoformat()
        return CURRENT_DIR / season / f"league_player_games_{today}.json"
    return HISTORICAL_DIR / season / "league_player_games.json"


def _should_skip(path: Path, force: bool) -> bool:
    """Idempotence check: past-season file that already exists and is
    non-empty is reused unless --force. Current-season always refetches
    (daily snapshot)."""
    if force:
        return False
    if not path.exists():
        return False
    try:
        data = json.loads(path.read_text())
        rows = data.get("resultSets", [{}])[0].get("rowSet", [])
        return len(rows) > 0
    except (json.JSONDecodeError, KeyError, IndexError):
        return False


def fetch_season(season: str, force: bool = False):
    out_path = _out_path(season)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if season != SEASON and _should_skip(out_path, force):
        print(f"[league-player-games] {season}: already cached at {out_path} — skip (pass --force to refetch)")
        return

    print(f"[league-player-games] fetching {season} …")
    endpoint = fetch_with_retries(
        leaguegamelog.LeagueGameLog,
        season=season,
        season_type_all_star="Regular Season",
        player_or_team_abbreviation="P",
        timeout=TIMEOUT,
    )
    data = json.loads(endpoint.get_json())

    out_path.write_text(json.dumps(data))
    rows = data["resultSets"][0]["rowSet"]
    print(f"[league-player-games] wrote {out_path} ({len(rows)} player-game rows)")


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", default=SEASON,
                        help=f"Season to fetch (default: current {SEASON}).")
    parser.add_argument("--force", action="store_true",
                        help="Refetch a past season even if already cached.")
    args = parser.parse_args()
    fetch_season(args.season, args.force)


if __name__ == "__main__":
    run()
