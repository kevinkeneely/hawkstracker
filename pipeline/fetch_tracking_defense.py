"""
Fetch league-wide player tracking DEFENSIVE FG% ALLOWED.

Each row shows how opponents shot when the player was the closest
defender. Key columns: D_FGA (field goals attempted vs this defender),
D_FG_PCT (opponent FG% when defended by this player), NORMAL_FG_PCT
(what those shooters normally shoot overall), PCT_PLUSMINUS (the gap -
negative means the defender is suppressing shots below opponents' usual
rate = good defender).

Saves raw to data/raw/<SEASON>/league_defense_tracking_<date>.json for
consumption by transform_tracking_defense.py.

Season handling: defaults to pipeline.config.SEASON (the daily cron's
current season). Pass --season 2024-25 to backfill a historical season.
Dec 29, 2026: added --season for HIM v3 feature backfill.
"""

import argparse
import json
from datetime import date
from pathlib import Path

from nba_api.stats.endpoints import leaguedashptdefend

from pipeline.config import SEASON as DEFAULT_SEASON
from pipeline.fetch import TIMEOUT, fetch_with_retries


def run(season: str = DEFAULT_SEASON):
    out_dir = Path("data/raw") / season
    print(f"[tracking-defense] fetching league-wide defensive FG% allowed for {season}")
    endpoint = fetch_with_retries(
        leaguedashptdefend.LeagueDashPtDefend,
        season=season,
        season_type_all_star="Regular Season",
        per_mode_simple="PerGame",
        defense_category="Overall",
        timeout=TIMEOUT,
    )
    raw = endpoint.get_json()
    data = json.loads(raw)

    rs = data["resultSets"][0]
    row_count = len(rs["rowSet"])

    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"league_defense_tracking_{date.today().isoformat()}.json"
    out_path.write_text(json.dumps(data))

    print(f"[tracking-defense] wrote {out_path} ({row_count} players)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", default=DEFAULT_SEASON,
                        help=f"Season to fetch (default: {DEFAULT_SEASON})")
    args = parser.parse_args()
    run(season=args.season)
