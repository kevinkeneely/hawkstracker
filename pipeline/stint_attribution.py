"""
Stint attribution helpers — map stints (10 on-floor player IDs + home/away
possessions) to per-team and per-(player, team) possession counts.

These helpers are shared by:
  - pipeline/build_him_ratings.py   (production — writes him-{season}.json)
  - scripts/validate_him_hwins.py   (validation — team-sum sanity check)

Keeping them in one place means changes to the attribution convention (e.g.,
switching from (home+away)/2 averaging to something else) propagate to both
production and validation at once.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

APP_PUBLIC = Path("app/public")
HOME_COLS = [f"home_{i}" for i in range(1, 6)]
AWAY_COLS = [f"away_{i}" for i in range(1, 6)]


def game_teams_from_schedule(season: str) -> dict[str, tuple[int, int]]:
    """Return {game_id: (home_tid, away_tid)} from league_schedule-{season}.json."""
    sched = json.loads((APP_PUBLIC / f"league_schedule-{season}.json").read_text())
    # Build team_tricode → team_id lookup
    tri_to_tid: dict[str, int] = {}
    for tid_s, tinfo in sched["schedules_by_team"].items():
        tri_to_tid[tinfo["team_tricode"]] = int(tid_s)

    # For each team's schedule, map game_id → that team's perspective
    game_teams: dict[str, tuple[int, int]] = {}
    for tid_s, tinfo in sched["schedules_by_team"].items():
        tid = int(tid_s)
        for g in tinfo.get("games", []):
            gid = g.get("game_id")
            if not gid or g.get("status_code") != 3:
                continue
            opp_tri = g.get("opp_tricode", "")
            opp_tid = tri_to_tid.get(opp_tri)
            if opp_tid is None:
                continue
            if g.get("home_away") == "home":
                game_teams[gid] = (tid, opp_tid)
            else:
                game_teams.setdefault(gid, (opp_tid, tid))
    return game_teams


def player_team_possessions(
    stints: pd.DataFrame,
    game_teams: dict,
) -> dict[tuple[int, int], float]:
    """{(player_id, team_id): total effective possessions on floor for that player}.

    Each stint attributes (home_poss + away_poss) / 2 to each on-floor player's
    team. HIM = o_impact + d_impact is the sum of two per-100-of-DIFFERENT-side
    rates, so attribution requires AVERAGING the two sides, not summing them.
    """
    totals: dict[tuple[int, int], float] = {}
    home_arr = stints[HOME_COLS].to_numpy()
    away_arr = stints[AWAY_COLS].to_numpy()
    gids = stints["game_id"].to_numpy()
    home_poss = stints["home_poss"].to_numpy(dtype=float)
    away_poss = stints["away_poss"].to_numpy(dtype=float)

    missing_games: set[str] = set()
    for i in range(len(stints)):
        gid = str(gids[i])
        teams = game_teams.get(gid)
        if teams is None:
            missing_games.add(gid)
            continue
        home_tid, away_tid = teams
        stint_eff_poss = (home_poss[i] + away_poss[i]) / 2.0
        for pid in home_arr[i]:
            if pid:
                key = (int(pid), home_tid)
                totals[key] = totals.get(key, 0.0) + stint_eff_poss
        for pid in away_arr[i]:
            if pid:
                key = (int(pid), away_tid)
                totals[key] = totals.get(key, 0.0) + stint_eff_poss
    if missing_games:
        print(
            f"  WARNING: {len(missing_games)} game_ids not found in schedule "
            f"(stints will be ignored)"
        )
    return totals
