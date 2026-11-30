"""
Phase 9: compute per-player per-36 priors used by the padding-based per-stat
projection in app/src/lib/playerProjections.js.

For each player who logged ≥200 total MIN in the PRIOR season (2025-26), emit
their per-36 rate for each counting stat we project. Players below that
threshold fall back to the league-wide average at projection time.

Input:  data/backtest/league_player_game_logs-<PRIOR_SEASON>.json
Output: app/public/player_priors-<SEASON>.json
    {
      season: "2026-27",
      prior_season: "2025-26",
      min_total_qualifier: 200,
      league: { pts, reb, ast, fg3m, stl, blk, tov },   // fallback
      players: { "<player_id>": { pts, reb, ast, ... } }
    }

Small file (~500 players × 7 stats = few KB), safe to ship via Netlify.
Runs daily to pick up the inevitable new 2025-26 totals NBA.com publishes
(stat corrections, etc.), though the file is effectively static once the
prior season ends.
"""

import argparse
import json
from pathlib import Path

from pipeline.config import SEASON

STATS = ["pts", "reb", "ast", "fg3m", "stl", "blk", "tov"]
MIN_TOTAL_QUALIFIER = 200   # min total MIN in prior season to use that
                             # player's own prior; below this we fall back
                             # to the league per-36 average.

LOG_PATH = Path("data/backtest/league_player_game_logs-{season}.json")
OUT_PATH = Path("app/public/player_priors-{season}.json")


def _prior_season(season: str) -> str:
    """'2026-27' → '2025-26'."""
    start = int(season.split("-")[0])
    return f"{start - 1}-{str(start)[-2:]}"


def _per36(total_events: float, total_min: float) -> float:
    if not total_min:
        return 0.0
    return total_events / total_min * 36


def compute_priors(current_season: str):
    prior_season = _prior_season(current_season)
    log_path = Path(str(LOG_PATH).format(season=prior_season))
    if not log_path.exists():
        raise FileNotFoundError(
            f"Prior-season game log missing: {log_path}\n"
            f"Run: python3 -m pipeline.fetch_league_player_game_logs --season {prior_season}\n"
            f"then: python3 -m pipeline.transform_league_player_game_logs --season {prior_season}"
        )

    data = json.loads(log_path.read_text())
    rows = data.get("rows", [])
    print(f"[priors] reading {log_path} ({len(rows)} rows)")

    # Accumulate per-player totals + a league-wide aggregate for the fallback.
    per_player = {}  # pid → {totals: {}, total_min}
    league_totals = {k: 0 for k in STATS}
    league_total_min = 0

    for r in rows:
        mn = r.get("min") or 0
        if mn <= 0:
            continue
        league_total_min += mn
        for k in STATS:
            league_totals[k] += r.get(k) or 0

        pid = r["player_id"]
        if pid not in per_player:
            per_player[pid] = {"totals": {k: 0 for k in STATS}, "total_min": 0}
        e = per_player[pid]
        e["total_min"] += mn
        for k in STATS:
            e["totals"][k] += r.get(k) or 0

    # League fallback
    league = {k: round(_per36(league_totals[k], league_total_min), 3) for k in STATS}

    # Per-player priors (qualified only)
    players = {}
    for pid, e in per_player.items():
        if e["total_min"] < MIN_TOTAL_QUALIFIER:
            continue
        players[str(pid)] = {
            k: round(_per36(e["totals"][k], e["total_min"]), 3) for k in STATS
        }

    out_path = Path(str(OUT_PATH).format(season=current_season))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out = {
        "season": current_season,
        "prior_season": prior_season,
        "min_total_qualifier": MIN_TOTAL_QUALIFIER,
        "league": league,
        "players": players,
    }
    out_path.write_text(json.dumps(out, indent=2))
    print(f"[priors] wrote {out_path} ({len(players)} per-player priors, "
          f"league fallback: {league})")


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", default=SEASON)
    args = parser.parse_args()
    compute_priors(args.season)


if __name__ == "__main__":
    run()
