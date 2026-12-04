"""
Build per-team player stats files for the league-wide Player Stats tab.

Phase A1 of the league-wide pivot (opened Dec 3; see post-launch-followups #36
context). The existing hawksData-<SEASON>.json covers Hawks players only;
the frontend's PlayerStatsTable component was built against that enriched
shape. When the Phase 2 TeamPicker moved the active team to a dropdown,
non-Hawks teams fell back to a stripped NonHawksStatsView with a basic
HTML table and no sortable columns, sparklines, or hover tooltips.

This transform emits one file per team at
  app/public/team_player_stats-<TEAM_ID>-<SEASON>.json
in the exact same shape hawksData.players[] uses today (for the Stats tab
columns), so the frontend can drop in PlayerStatsTable unchanged by swapping
its data source based on the active team.

What's covered (Phase A1):
  - Traditional per-game (ppg, rpg, apg, ...) from league_base
  - Advanced rates (reb_pct, ast_pct, tov_pct, efg_pct, ts_pct, usg_pct,
    off_rating, def_rating, net_rating, pace, fta_rate) from league_advanced
  - Season totals (pts_total, reb_total, ..., fga_total, fta_total)
    from league_totals (fetched by fetch_league_totals.py)
  - Per-36 values + percentiles via attach_pctiles_to_players()
    (shared helper with transform.py's Hawks path)
  - Percentile pools from the same league-wide source transform.py uses -
    so a non-Hawks player's pctile is directly comparable to a Hawks player's
  - Custom metrics (per, ffos, pis, twi_plus and their _pctile values)
    from league_leaderboards-<SEASON>.json

What's NOT covered (Phase A2 - separate session):
  - shooting_tracking.{cs, pullup}.fg3_pct nested block
  - defense_tracking.{d_fg_pct, pct_plusminus} nested block
  Non-Hawks users clicking the Advanced tab after Phase A1 ships will see
  the rates columns populated but the Shooting and Defense sections empty
  until A2 lands.

Verification:
  - Hawks team file (team_id=1610612737) is written alongside the other
    29. The frontend keeps using hawksData.json for ATL - the ATL file
    is produced for diff-comparison regression checks only.
  - Spot-check a non-Hawks player's pctile here against Hawks pctile pool
    (both computed from the same league_base + league_advanced raws).
"""

import json
import os
from datetime import date
from pathlib import Path

from pipeline.config import SEASON
from pipeline.transform import (
    load_raw,
    rows_as_dicts,
    build_league_pctile_pools,
    attach_pctiles_to_players,
)
from pipeline.transform_defensive_rates import (
    build_league_stl_blk_rates,
    compute_percentile,
)

OUT_DIR = Path("app/public")
ROSTERS_PATH = OUT_DIR / f"team_rosters-{SEASON}.json"
LEADERBOARDS_PATH = OUT_DIR / f"league_leaderboards-{SEASON}.json"
# Phase A2 (Dec 3): per-team tracking enrichment dirs, already written by
# transform_hawks_shooting_tracking and transform_hawks_defense_tracking
# (both of which already emit all-30-teams files as of Dec 2's Phase 1
# pipeline work). We just merge the right blocks into each team's player
# records below.
SHOOTING_TRACKING_DIR = OUT_DIR / "shooting_tracking"
DEFENSE_TRACKING_DIR = OUT_DIR / "defense_tracking"

# Field maps per raw source. Mirrors transform.py's FIELDS but tuned for the
# league-wide raws (which carry TEAM_ID so we can filter per team).
LEAGUE_BASE_FIELDS = {
    "PLAYER_ID": "id",
    "PLAYER_NAME": "name",
    "TEAM_ID": "team_id",
    "TEAM_ABBREVIATION": "team_tricode",
    "AGE": "age",
    "GP": "gp",
    "W": "w",
    "L": "l",
    "MIN": "mpg",
    "PTS": "ppg",
    "REB": "rpg",
    "OREB": "orpg",
    "DREB": "drpg",
    "AST": "apg",
    "STL": "spg",
    "BLK": "bpg",
    "TOV": "tov",
    "FG_PCT": "fg_pct",
    "FG3_PCT": "fg3_pct",
    "FT_PCT": "ft_pct",
}

LEAGUE_ADVANCED_FIELDS = {
    "OFF_RATING": "off_rating",
    "DEF_RATING": "def_rating",
    "NET_RATING": "net_rating",
    "TS_PCT": "ts_pct",
    "EFG_PCT": "efg_pct",
    "USG_PCT": "usg_pct",
    "AST_PCT": "ast_pct",
    "TM_TOV_PCT": "tov_pct",   # rescaled /100 below to match 0-1 convention
    "REB_PCT": "reb_pct",
    "PACE": "pace",
    "PIE": "pie",
}

LEAGUE_TOTALS_FIELDS = {
    "MIN": "min_total",
    "PTS": "pts_total",
    "REB": "reb_total",
    "OREB": "oreb_total",
    "DREB": "dreb_total",
    "AST": "ast_total",
    "STL": "stl_total",
    "BLK": "blk_total",
    "TOV": "tov_total",
    "FGM": "fgm_total",
    "FGA": "fga_total",
    "FG3M": "fg3m_total",
    "FG3A": "fg3a_total",
    "FTM": "ftm_total",
    "FTA": "fta_total",
}

# Metric fields to pull from league_leaderboards per player (if present).
LEADERBOARD_METRIC_FIELDS = [
    "per", "per_pctile",
    "ffos", "ffos_pctile",
    "pis", "pis_pctile",
    "twi_plus", "twi_plus_pctile",
]


def build_league_player_index():
    """Merge league_base + league_advanced + league_totals by PLAYER_ID.

    Returns dict: player_id -> player dict with all the fields PlayerStatsTable
    reads. Does NOT yet have pctiles or custom metrics; attach those downstream.
    """
    players = {}

    # 1. Base (PerGame)
    base_rows = rows_as_dicts(load_raw("league_base"))
    for row in base_rows:
        pid = row["PLAYER_ID"]
        p = {}
        for src, dst in LEAGUE_BASE_FIELDS.items():
            if src in row:
                p[dst] = row[src]
        players[pid] = p

    # 2. Advanced - layered on top of base rows
    adv_rows = rows_as_dicts(load_raw("league_advanced"))
    for row in adv_rows:
        pid = row["PLAYER_ID"]
        if pid not in players:
            # Advanced has a player not in base (shouldn't happen but guard)
            continue
        for src, dst in LEAGUE_ADVANCED_FIELDS.items():
            if src in row:
                players[pid][dst] = row[src]
        # Normalize tov_pct from percent (11.1) to decimal (0.111) to match
        # transform.py's convention. All other _pct fields arrive as decimals.
        if players[pid].get("tov_pct") is not None:
            players[pid]["tov_pct"] = players[pid]["tov_pct"] / 100

    # 3. Totals
    tot_rows = rows_as_dicts(load_raw("league_totals"))
    for row in tot_rows:
        pid = row["PLAYER_ID"]
        if pid not in players:
            continue
        for src, dst in LEAGUE_TOTALS_FIELDS.items():
            if src in row:
                players[pid][dst] = row[src]

    # 4. Derived: fta_rate = FTA / FGA (mirrors transform.py's build_players
    # computation but uses totals columns we just attached).
    for p in players.values():
        fga = p.get("fga_total")
        fta = p.get("fta_total")
        if fga and fga > 0 and fta is not None:
            p["fta_rate"] = fta / fga
        else:
            p["fta_rate"] = None

    return players


def load_leaderboard_metrics():
    """Return dict: player_id -> {per, per_pctile, ffos, ...} from leaderboards.

    Players below the min_gp threshold aren't in leaderboards and get no entry;
    frontend treats missing metric fields the same as unqualified players.
    """
    if not LEADERBOARDS_PATH.exists():
        print(f"  WARN: {LEADERBOARDS_PATH} missing - custom metrics will be absent")
        return {}
    d = json.load(open(LEADERBOARDS_PATH))
    out = {}
    for p in d.get("players", []):
        pid = p.get("id")
        if pid is None:
            continue
        out[pid] = {f: p.get(f) for f in LEADERBOARD_METRIC_FIELDS if f in p}
    return out


def load_team_tracking_block(team_id, dir_path, block_key):
    """Load app/public/<dir>/<team_id>-<SEASON>.json and return {player_id: block_dict}.

    `block_key` is the per-player field name holding the enrichment nested
    block (e.g. "shooting_tracking" or "defense_tracking") inside each
    player entry. Returns empty dict if the file doesn't exist — the
    tracking pipeline may lag behind on an early-season run.
    """
    path = dir_path / f"{team_id}-{SEASON}.json"
    if not path.exists():
        return {}
    data = json.load(open(path))
    out = {}
    for pl in data.get("players", []):
        pid = pl.get("id")
        block = pl.get(block_key)
        if pid is not None and block is not None:
            out[pid] = block
    return out


def load_team_rosters():
    """Return dict: team_id (int) -> {tricode, name, player_positions: {player_id: pos}}.

    team_rosters-<SEASON>.json's teams dict is keyed by team_id as STRING
    (see the Dec 3 NonHawksRapmView bug fix for context).
    """
    if not ROSTERS_PATH.exists():
        raise FileNotFoundError(
            f"{ROSTERS_PATH} not found - run transform_team_rosters first"
        )
    d = json.load(open(ROSTERS_PATH))
    out = {}
    for team_id_str, team in d.get("teams", {}).items():
        team_id_int = int(team_id_str)
        positions = {}
        for pl in team.get("players", []):
            positions[pl.get("player_id")] = pl.get("position")
        out[team_id_int] = {
            "tricode": team.get("tricode"),
            "name": team.get("name"),
            "player_positions": positions,
        }
    return out


def run():
    print(f"Building per-team player stats for {SEASON}")

    # One pool build, shared across all 30 teams.
    pg_pools, p36_pools = build_league_pctile_pools()
    print(f"  built league pctile pools ({len(pg_pools)} per-game fields, {len(p36_pools)} per-36 fields)")

    # One league-wide player index, filtered per team below.
    all_players = build_league_player_index()
    print(f"  merged league_base + league_advanced + league_totals: {len(all_players)} players")

    # Custom metrics + team rosters (for positions + names/tricodes).
    metrics_by_pid = load_leaderboard_metrics()
    print(f"  loaded leaderboard metrics for {len(metrics_by_pid)} players")

    # STL%/BLK% + their pctiles via the factored helper from
    # transform_defensive_rates. Uses the same formula and the same qualified
    # pool the Hawks path uses, so a non-Hawks player's blk_pct_pctile is
    # directly comparable to a Hawks player's.
    stl_blk_by_pid, stl_pool, blk_pool = build_league_stl_blk_rates(verbose=False)
    print(f"  built STL%/BLK% pools: {len(stl_pool)} STL, {len(blk_pool)} BLK (min 200 min)")

    teams_by_id = load_team_rosters()
    print(f"  loaded {len(teams_by_id)} team rosters")

    today = date.today().isoformat()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    written = 0
    for team_id, team in teams_by_id.items():
        # Filter league players to those on this team's roster. We go by
        # TEAM_ID from league_base rather than roster membership so a player
        # who moved mid-season to another team doesn't double-appear; the
        # NBA API reports their current team in league_base.
        team_players = [
            {**p} for p in all_players.values() if p.get("team_id") == team_id
        ]

        # Attach position from the team roster.
        for p in team_players:
            p["pos"] = team["player_positions"].get(p["id"])

        # Attach pctiles + per-36 values + qualified flag via the shared
        # helper. Uses the exact same league pool transform.py uses for Hawks.
        attach_pctiles_to_players(team_players, pg_pools, p36_pools)

        # Attach custom metrics (per, ffos, pis, twi+) from leaderboards.
        # Players below the min_gp threshold just don't get these fields.
        for p in team_players:
            metrics = metrics_by_pid.get(p["id"])
            if metrics:
                p.update(metrics)

        # Attach STL%/BLK% + their pctiles. Rate values flow for every player
        # the formula can resolve (even sub-200-min); pctiles only reflect the
        # qualified pool so a 2-min cameo doesn't rank in the 99th.
        for p in team_players:
            stl_pct, blk_pct = stl_blk_by_pid.get(p["id"], (None, None))
            p["stl_pct"] = stl_pct
            p["blk_pct"] = blk_pct
            p["stl_pct_pctile"] = compute_percentile(stl_pct, stl_pool)
            p["blk_pct_pctile"] = compute_percentile(blk_pct, blk_pool)

        # Phase A2: merge the per-team tracking nested blocks (already written
        # by transform_hawks_shooting_tracking and transform_hawks_defense_tracking,
        # both of which emit all-30-teams files). PlayerStatsTable reads these
        # directly as p.shooting_tracking.cs.fg3_pct.{value,pctile} and
        # p.defense_tracking.d_fg_pct.{value,pctile}, so merging them in here
        # populates the Advanced mode's Shooting + Defense sections for
        # non-Hawks teams without any PlayerStatsTable change.
        shooting_by_pid = load_team_tracking_block(
            team_id, SHOOTING_TRACKING_DIR, "shooting_tracking"
        )
        defense_by_pid = load_team_tracking_block(
            team_id, DEFENSE_TRACKING_DIR, "defense_tracking"
        )
        for p in team_players:
            shooting = shooting_by_pid.get(p["id"])
            defense = defense_by_pid.get(p["id"])
            if shooting is not None:
                p["shooting_tracking"] = shooting
            if defense is not None:
                p["defense_tracking"] = defense

        # Sort by mpg desc for stable display order (matches transform.py).
        team_players.sort(key=lambda p: p.get("mpg") or 0, reverse=True)

        output = {
            "season": SEASON,
            "updated": today,
            "team_id": team_id,
            "team_tricode": team["tricode"],
            "team_name": team["name"],
            "players": team_players,
        }

        out_path = OUT_DIR / f"team_player_stats-{team_id}-{SEASON}.json"
        with open(out_path, "w") as f:
            json.dump(output, f, indent=2)
        written += 1

    print(f"  wrote {written} per-team files to {OUT_DIR}/team_player_stats-*-{SEASON}.json")
    print("Done.")


if __name__ == "__main__":
    run()
