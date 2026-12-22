"""
Fetch per-team Advanced player stats for teams that have mid-season-
traded players. Used by transform_team_player_stats_splits.py to merge
Advanced-tab fields (USG%, AST%, TOV%, REB%, ORtg, DRtg, NetRtg, Pace,
EFG%, TS%, PIE) into the per-team splits entries.

post-launch-followups #46 — v2 (Advanced scope, Dec 21, 2026).

Strategy:
  1. Scan app/public/player_game_logs/*-<SEASON>.json for multi-team
     players; collect the set of team_ids they played for.
  2. For each such team, fetch TeamPlayerDashboard with MeasureType=Advanced
     — this returns every player's stats FOR THAT TEAM ONLY (so a traded
     player's entry has his team-filtered Advanced stats).
  3. Save one raw file per team at
       data/raw/<SEASON>/team_advanced_splits_<team_id>_<date>.json
     so transform_team_player_stats_splits.py can read without re-fetching.

Rate limit: 1.5s per call. Only teams with traded players get fetched.
2025-26: 28 teams × 1.5s = ~45s. 2026-27: 10 teams × 1.5s = ~15s.
"""

import json
import os
import time
from datetime import date
from pathlib import Path

from nba_api.stats.endpoints import teamplayerdashboard

from pipeline.fetch import TIMEOUT, fetch_with_retries

SEASON = os.environ.get("HAWKSTRACKER_SEASON", "2026-27")

GAME_LOGS_DIR = Path("app/public/player_game_logs")
TEAM_ROSTERS = Path(f"app/public/team_rosters-{SEASON}.json")
RAW_DIR = Path("data/raw") / SEASON

RATE_LIMIT = 1.5


def _teams_with_traded_players():
    """Scan player_game_logs for multi-team players; return set of team_ids."""
    try:
        rosters = json.loads(TEAM_ROSTERS.read_text())
    except FileNotFoundError:
        print(f"  [ERROR] {TEAM_ROSTERS} not found — cannot resolve tricode→team_id")
        return set()
    tricode_to_id = {
        info.get("tricode"): int(tid)
        for tid, info in rosters.get("teams", {}).items()
        if info.get("tricode")
    }

    team_ids = set()
    for gl_file in GAME_LOGS_DIR.glob(f"*-{SEASON}.json"):
        try:
            d = json.loads(gl_file.read_text())
        except Exception:
            continue
        tricodes = {g.get("team_tricode") for g in d.get("games", []) if g.get("team_tricode")}
        if len(tricodes) > 1:
            for tc in tricodes:
                if tc in tricode_to_id:
                    team_ids.add(tricode_to_id[tc])
    return team_ids


def _fetch_team_advanced(team_id):
    result = fetch_with_retries(
        teamplayerdashboard.TeamPlayerDashboard,
        team_id=team_id,
        season=SEASON,
        season_type_all_star="Regular Season",
        measure_type_detailed_defense="Advanced",
        per_mode_detailed="PerGame",
        timeout=TIMEOUT,
    )
    return json.loads(result.get_json())


def main():
    team_ids = _teams_with_traded_players()
    print(f"Teams with multi-team players for {SEASON}: {len(team_ids)}")

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    today = date.today().isoformat()
    for tid in sorted(team_ids):
        out = RAW_DIR / f"team_advanced_splits_{tid}_{today}.json"
        try:
            raw = _fetch_team_advanced(tid)
            out.write_text(json.dumps(raw))
            print(f"  team {tid}: {out.name}")
            time.sleep(RATE_LIMIT)
        except Exception as e:
            print(f"  team {tid}: FAILED {e}")
    print("Done.")


if __name__ == "__main__":
    main()
