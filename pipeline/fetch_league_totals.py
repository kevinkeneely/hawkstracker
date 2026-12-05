"""
Fetch league-wide player season TOTALS (base measure type, PerMode=Totals).

The existing totals_<date>.json file is Hawks-only (~15 rows); for the
league-wide player stats transform (Phase A1 of the league-wide pivot,
opened Dec 3) we need season totals for all ~488 players so non-Hawks
teams' Player Stats tables can show exact pts_total / reb_total / etc.
columns in the Totals view.

Why a separate fetch rather than deriving `pts_total = ppg * gp` from
league_base: NBA.com's PerGame values are rounded to 1 decimal, so the
product is off by the rounding error * gp. Small per cell but visible
to anyone comparing against the real season total.

Saves one raw file per run:
  data/raw/<SEASON>/league_totals_<date>.json

Rate limit: one API call per run. Safe to call before or after the
other league-wide fetchers (league_base, league_advanced) in the
daily refresh chain; no ordering dependency.
"""

import json
from datetime import date
from pathlib import Path

from nba_api.stats.endpoints import leaguedashplayerstats

from pipeline.config import SEASON
from pipeline.fetch import TIMEOUT, fetch_with_retries

OUT_DIR = Path("data/raw") / SEASON


def _fetch_league_totals(season=SEASON):
    """League-wide player stats, Totals mode. No team filter."""
    result = leaguedashplayerstats.LeagueDashPlayerStats(
        season=season,
        per_mode_detailed="Totals",
        measure_type_detailed_defense="Base",
        timeout=TIMEOUT,
    )
    return result.get_dict()


def run():
    print(f"Fetching league-wide totals for {SEASON}")
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    data = fetch_with_retries(_fetch_league_totals)
    rows = len(data["resultSets"][0]["rowSet"])

    today = date.today().isoformat()
    out_path = OUT_DIR / f"league_totals_{today}.json"
    with open(out_path, "w") as f:
        json.dump(data, f)
    print(f"  saved {rows} rows -> {out_path}")


if __name__ == "__main__":
    run()
