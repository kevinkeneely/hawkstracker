"""
Compute Hawks players' STL% and BLK% and percentile vs full league.

NBA.com's API does not provide STL% or BLK% directly. We compute them from
per-game steals/blocks + minutes + team-level opponent possessions and shot
attempts, using the Basketball Reference formulas:

    OppPoss = OppFGA + 0.4*OppFTA
            - 1.07 * (OppOREB / (OppOREB + TmDREB)) * (OppFGA - OppFGM)
            + OppTOV

    STL% = 100 * (STL * TmMP) / (MP * OppPoss)
    BLK% = 100 * (BLK * TmMP) / (MP * (OppFGA - OppFG3A))

Where TmMP = team game-minutes played, MP = player minutes played,
OppPoss = opponent possessions. Note: Basketball Reference's published
formula uses "TmMP / 5" because their "TmMP" convention means total
player-minutes (= game-minutes * 5). NBA.com's team MIN column is already
game-minutes, so we drop the /5. All inputs are per-game; units cancel.

The league percentile pool is built by computing STL%/BLK% for every NBA
player (using THEIR team's opponent-pace numbers), filtered to players with
MP*GP >= MIN_PLAYED_THRESHOLD so tiny samples don't skew percentiles.

Reads: data/raw/<SEASON>/league_base_<date>.json       (per-player STL/BLK/MP/GP/TEAM_ID)
       data/raw/<SEASON>/team_base_<date>.json         (TmDREB, TmMP per team)
       data/raw/<SEASON>/team_opponent_<date>.json     (OppFGA/FGM/FG3A/FTA/OREB/TOV per team)
Reads+writes: app/public/hawksData.json
             (adds stl_pct, blk_pct, stl_pct_pctile, blk_pct_pctile to each Hawks player)

Must run AFTER transform.py (writes hawksData.json) and after fetch.py
(writes the league_base, team_base, team_opponent raw files).
"""

import argparse
import json
from pathlib import Path

from pipeline.config import SEASON, HAWKS_DATA_FILENAME

HAWKS_DATA = Path("app/public") / HAWKS_DATA_FILENAME
LEADERBOARDS = Path("app/public") / f"league_leaderboards-{SEASON}.json"
RAW_DIR = Path("data/raw") / SEASON

# Match transform.py's MIN_PLAYED_THRESHOLD. Pool excludes players below this,
# so a 2-minute cameo with 1 steal doesn't register as a 50% STL%.
MIN_PLAYED_THRESHOLD = 200


def latest_file(pattern: str, season: str = SEASON) -> Path:
    raw_dir = Path("data/raw") / season
    files = sorted(raw_dir.glob(pattern))
    if not files:
        raise FileNotFoundError(f"No {pattern} in {raw_dir} — run fetch.py first")
    return files[-1]


def load_rows(pattern: str, season: str = SEASON) -> list[dict]:
    data = json.loads(latest_file(pattern, season=season).read_text())
    rs = data["resultSets"][0]
    return [dict(zip(rs["headers"], row)) for row in rs["rowSet"]]


def compute_team_pace(team_base_rows: list[dict], team_opp_rows: list[dict]) -> dict:
    """Return {team_id: {opp_poss, opp_fga_minus_fg3a, tm_mp}} per-game values."""
    base_by_id = {r["TEAM_ID"]: r for r in team_base_rows}
    pace = {}
    for opp in team_opp_rows:
        tid = opp["TEAM_ID"]
        base = base_by_id.get(tid)
        if base is None:
            continue
        opp_fga  = opp.get("OPP_FGA")  or 0
        opp_fgm  = opp.get("OPP_FGM")  or 0
        opp_fg3a = opp.get("OPP_FG3A") or 0
        opp_fta  = opp.get("OPP_FTA")  or 0
        opp_oreb = opp.get("OPP_OREB") or 0
        opp_tov  = opp.get("OPP_TOV")  or 0
        tm_dreb  = base.get("DREB")    or 0
        tm_mp    = base.get("MIN")     or 0
        oreb_rate_denom = (opp_oreb + tm_dreb) or 1  # avoid div/0
        opp_poss = (
            opp_fga
            + 0.4 * opp_fta
            - 1.07 * (opp_oreb / oreb_rate_denom) * (opp_fga - opp_fgm)
            + opp_tov
        )
        pace[tid] = {
            "opp_poss": opp_poss,
            "opp_fga_minus_fg3a": opp_fga - opp_fg3a,
            "tm_mp": tm_mp,
        }
    return pace


def compute_player_rates(player: dict, team_pace: dict) -> tuple[float | None, float | None]:
    """Return (stl_pct, blk_pct) for one player row, or (None, None) if insufficient data."""
    tid = player.get("TEAM_ID")
    pace = team_pace.get(tid)
    if pace is None:
        return None, None
    mp  = player.get("MIN")
    stl = player.get("STL")
    blk = player.get("BLK")
    tm_mp = pace["tm_mp"]
    opp_poss = pace["opp_poss"]
    opp_2pa = pace["opp_fga_minus_fg3a"]
    if not mp or not tm_mp or not opp_poss:
        return None, None
    stl_pct = ((stl or 0) * tm_mp) / (mp * opp_poss) if stl is not None else None
    blk_pct = ((blk or 0) * tm_mp) / (mp * opp_2pa)  if (blk is not None and opp_2pa) else None
    return stl_pct, blk_pct


def compute_percentile(value, pool: list) -> float | None:
    valid = [v for v in pool if v is not None]
    if not valid or value is None:
        return None
    below = sum(1 for v in valid if v < value)
    return below / len(valid)


def build_league_stl_blk_rates(verbose: bool = False, season: str = SEASON):
    """Compute STL%/BLK% for every league player and return the qualified pools.

    Returns (rates_by_pid, stl_pool, blk_pool):
      - rates_by_pid: {player_id: (stl_pct, blk_pct)} for ALL 488 league players
        (rates are None where the formula can't resolve — missing minutes,
        unknown team pace, etc.).
      - stl_pool / blk_pool: lists of valid rates for players above
        MIN_PLAYED_THRESHOLD total minutes, for percentile ranking.

    Extracted Dec 3 (Phase A1 of the league-wide pivot) so the per-team
    player-stats transform can share the exact same rate values and pool
    with the Hawks path rather than duplicating the formula.
    """
    league   = load_rows("league_base_*.json", season=season)
    tm_base  = load_rows("team_base_*.json", season=season)
    tm_opp   = load_rows("team_opponent_*.json", season=season)
    if verbose:
        print(f"[def_rates] loaded {len(league)} league players, "
              f"{len(tm_base)} team_base, {len(tm_opp)} team_opponent rows")

    team_pace = compute_team_pace(tm_base, tm_opp)
    if verbose:
        print(f"[def_rates] built pace table for {len(team_pace)} teams")

    stl_pool: list[float] = []
    blk_pool: list[float] = []
    rates_by_pid: dict[int, tuple[float | None, float | None]] = {}
    for row in league:
        stl_pct, blk_pct = compute_player_rates(row, team_pace)
        rates_by_pid[row["PLAYER_ID"]] = (stl_pct, blk_pct)
        total_min = (row.get("MIN") or 0) * (row.get("GP") or 0)
        if total_min >= MIN_PLAYED_THRESHOLD:
            if stl_pct is not None: stl_pool.append(stl_pct)
            if blk_pct is not None: blk_pool.append(blk_pct)
    if verbose:
        print(f"[def_rates] pool: {len(stl_pool)} STL%, {len(blk_pool)} BLK% "
              f"(min {MIN_PLAYED_THRESHOLD} total minutes to qualify)")
    return rates_by_pid, stl_pool, blk_pool


def run(season: str = SEASON):
    hawks_data_path = Path("app/public") / f"hawksData-{season}.json"
    leaderboards_path = Path("app/public") / f"league_leaderboards-{season}.json"
    rates_by_pid, stl_pool, blk_pool = build_league_stl_blk_rates(verbose=True, season=season)

    hawks = json.loads(hawks_data_path.read_text())
    updated = 0
    for player in hawks.get("players", []):
        stl_pct, blk_pct = rates_by_pid.get(player["id"], (None, None))
        player["stl_pct"] = stl_pct
        player["blk_pct"] = blk_pct
        player["stl_pct_pctile"] = compute_percentile(stl_pct, stl_pool)
        player["blk_pct_pctile"] = compute_percentile(blk_pct, blk_pool)
        updated += 1

    # Add stl/blk medians to the top-level league_medians dict transform.py
    # wrote earlier, so the Charts tab crosshair can read them from one place.
    def _median(vals):
        s = sorted(v for v in vals if v is not None)
        if not s: return None
        mid = len(s) // 2
        return s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2
    medians = hawks.setdefault("league_medians", {})
    medians["stl_pct"] = _median(stl_pool)
    medians["blk_pct"] = _median(blk_pool)

    hawks_data_path.write_text(json.dumps(hawks, indent=2))
    # Store is 0-1 decimal; multiply by 100 for the human-readable log line.
    def _fmt(v): return f"{v*100:.2f}" if v is not None else "n/a"
    print(f"[def_rates] wrote stl_pct/blk_pct onto {updated} Hawks players "
          f"(league medians: STL%={_fmt(medians['stl_pct'])}, BLK%={_fmt(medians['blk_pct'])})")

    # ─── League leaderboards: attach stl_pct, blk_pct, and reb_pct to each
    # player's `defense` block so the Leaders tab can rank the whole league
    # on these three advanced percentages (the Hawks already have them from
    # the loop above). reb_pct comes straight from NBA.com's league_advanced
    # REB_PCT column; stl_pct and blk_pct are the values we just computed.
    if not leaderboards_path.exists():
        print(f"[def_rates] skipped league leaderboards update — {leaderboards_path} missing")
        return
    advanced = load_rows("league_advanced_*.json", season=season)
    reb_pct_by_pid = {r["PLAYER_ID"]: r.get("REB_PCT") for r in advanced}
    lb = json.loads(leaderboards_path.read_text())
    lb_updated = 0
    for lp in lb.get("players", []):
        pid = lp["id"]
        stl_pct, blk_pct = rates_by_pid.get(pid, (None, None))
        defense = lp.setdefault("defense", {})
        defense["stl_pct"] = stl_pct
        defense["blk_pct"] = blk_pct
        defense["reb_pct"] = reb_pct_by_pid.get(pid)
        lb_updated += 1
    leaderboards_path.write_text(json.dumps(lb, indent=2))
    print(f"[def_rates] wrote stl_pct/blk_pct/reb_pct onto {lb_updated} "
          f"league leaderboards players")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Compute defensive rate stats for a season.")
    parser.add_argument(
        "--season",
        default=SEASON,
        metavar="YYYY-YY",
        help=f"Season to transform (default: {SEASON} from pipeline.config).",
    )
    args = parser.parse_args()
    run(season=args.season)
