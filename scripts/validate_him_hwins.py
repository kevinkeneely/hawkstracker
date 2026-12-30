"""
hWins calibration test — do team sums of HIM-derived player wins match
actual team wins?

The brainstorm's formula:
    hWins_player = (HIM_player - (-2.0)) * (season_poss_player / 100.0) / pts_per_win

The team-sum sanity check:
    actual_wins_T ≈ replacement_wins + sum(hWins_player for player ∈ team T)

If this holds within ~2-3 wins per team on average, HIM's magnitudes are well
calibrated. If it's badly off (teams summing to 20-30 wins when they won 50,
or vice versa), HIM has a systematic scaling bias that needs addressing before
the metric is trustworthy at the player level.

This script tests on a COMPLETED season (default 2025-26) so actual wins
are known for all 82 games.

Usage:
    python3 -m scripts.validate_him_hwins              # default 2025-26
    python3 -m scripts.validate_him_hwins --season 2025-26 --prior-season 2024-25
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression

from pipeline.nba_split_prior_rapm import fit_split_prior_rapm_multiyear
from pipeline.stint_attribution import (
    game_teams_from_schedule,
    player_team_possessions,
)

APP_PUBLIC = Path("app/public")

REPLACEMENT_LEVEL = -2.0   # HIM below which a player is "replacement"


def actual_wins_from_schedule(season: str) -> dict[int, tuple[int, int]]:
    """Return {team_id: (wins, losses)} for regular-season games only."""
    sched = json.loads((APP_PUBLIC / f"league_schedule-{season}.json").read_text())
    tri_to_tid = {tinfo["team_tricode"]: int(tid_s)
                  for tid_s, tinfo in sched["schedules_by_team"].items()}
    team_record: dict[int, list[int]] = {}
    for tid_s, tinfo in sched["schedules_by_team"].items():
        tid = int(tid_s)
        w = l = 0
        for g in tinfo.get("games", []):
            if g.get("status_code") != 3:
                continue
            if not g.get("game_id", "").startswith("002"):
                continue  # regular season only
            ts = g.get("team_score", 0) or 0
            opp = g.get("opp_score", 0) or 0
            if ts > opp:
                w += 1
            elif opp > ts:
                l += 1
        team_record[tid] = [w, l]
    return {tid: tuple(rec) for tid, rec in team_record.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", default="2025-26",
                    help="season to test on (default 2025-26)")
    ap.add_argument("--prior-season", default="2024-25",
                    help="prior-season features to use for v2 fit (default 2024-25)")
    ap.add_argument("--replacement-level", type=float, default=-2.0,
                    help="HIM value below which a player is replacement (default -2.0)")
    args = ap.parse_args()

    season = args.season
    prior_season = args.prior_season
    print(f"\n[hWins] testing HIM v2 magnitudes on {season} (prior_season={prior_season})\n")

    # Load data
    stints = pd.DataFrame(json.loads((APP_PUBLIC / f"stints-{season}.json").read_text())["stints"])
    pg_rows = json.loads((APP_PUBLIC / f"player_games-{season}.json").read_text())["rows"]
    player_games = pd.DataFrame(pg_rows)
    names_map = {r["player_id"]: r.get("player_name") or str(r["player_id"]) for r in pg_rows}
    use_lev = "w_lev" in stints.columns
    print(f"[hWins] loaded {len(stints):,} stints, {len(player_games):,} player-games (use_leverage={use_lev})")

    # Fit HIM v2 for this season
    print(f"\n[hWins] fitting HIM v2 for {season}...")
    t0 = time.time()
    ratings = fit_split_prior_rapm_multiyear(
        stints, player_games,
        prior_season=prior_season,
        alpha=2500.0,
        alpha_off=12000.0,  # HIM v3 Night 2
        alpha_def=10000.0,
        half_life_days=30.0,  # HIM v3 Night 1
        hca_prior=1.25,
        use_leverage=use_lev,
    )
    print(f"  ✓ fit in {time.time()-t0:.1f}s ({len(ratings):,} players rated)")
    him_by_pid = dict(zip(ratings["player_id"].astype(int), ratings["total_impact"].astype(float)))

    # Map stints → player-team-possessions
    print(f"\n[hWins] mapping stints to player-team possessions...")
    game_teams = game_teams_from_schedule(season)
    print(f"  {len(game_teams):,} games in schedule with both teams identified")
    pt_poss = player_team_possessions(stints, game_teams)
    print(f"  {len(pt_poss):,} (player, team) pairs with >0 possessions")

    # Actual team wins
    actual = actual_wins_from_schedule(season)
    print(f"  actual team records loaded for {len(actual)} teams")

    # Compute hWins per (player, team), aggregate per team
    # hWins = (HIM - replacement) * poss / 100 / pts_per_win
    # Equivalently: team_hwins_sum = sum((HIM_i - replacement) * poss_i) / (100 * pts_per_win)
    # Let numerator_T = sum((HIM_i - replacement) * poss_i) per team
    numerator: dict[int, float] = {}
    missing_him = 0
    for (pid, tid), poss in pt_poss.items():
        if pid not in him_by_pid:
            missing_him += 1
            continue
        him = him_by_pid[pid]
        numerator[tid] = numerator.get(tid, 0.0) + (him - args.replacement_level) * poss
    if missing_him > 0:
        print(f"  {missing_him} (player, team) pairs had no HIM rating (ignored)")

    # Build per-team table
    tids = sorted(set(actual.keys()) | set(numerator.keys()))
    rows = []
    for tid in tids:
        w, l = actual.get(tid, (0, 0))
        num = numerator.get(tid, 0.0)
        rows.append({
            "team_id": tid,
            "actual_wins": w,
            "actual_losses": l,
            "total_games": w + l,
            "numerator": num,  # sum((HIM - replacement) * poss) per team
        })
    df = pd.DataFrame(rows)

    # Fit pts_per_win and replacement_wins via linear regression:
    # actual_wins = replacement_wins + (1 / (100 * pts_per_win)) * numerator
    # So: slope_fit = 1 / (100 * pts_per_win), intercept = replacement_wins
    valid = df.loc[df["total_games"] >= 70]  # exclude teams with incomplete schedules
    X = valid[["numerator"]].to_numpy()
    y = valid["actual_wins"].to_numpy()
    reg = LinearRegression()
    reg.fit(X, y)
    intercept = float(reg.intercept_)
    slope = float(reg.coef_[0])
    if slope <= 0:
        print(f"\n  WARNING: fitted slope ≤ 0 ({slope:+.6f}) — HIM has no relationship to wins")
        pts_per_win_fit = float("inf")
    else:
        pts_per_win_fit = 1.0 / (100.0 * slope)

    # Compute predicted wins using fitted params
    df["predicted_wins"] = reg.intercept_ + slope * df["numerator"]
    df["error"] = df["predicted_wins"] - df["actual_wins"]

    # Also compute with a "textbook" pts_per_win = 32 and replacement = 17
    PTS_PER_WIN_DEFAULT = 32.0
    REPLACEMENT_WINS_DEFAULT = 17.0
    df["pred_default"] = REPLACEMENT_WINS_DEFAULT + df["numerator"] / (100.0 * PTS_PER_WIN_DEFAULT)
    df["error_default"] = df["pred_default"] - df["actual_wins"]

    print(f"\n━━━━━ Best-fit parameters (linear regression on team totals) ━━━━━")
    print(f"  replacement_wins:  {intercept:+.2f}  (theory expectation: ~15-20)")
    print(f"  pts_per_win:       {pts_per_win_fit:.2f}  (theory expectation: ~31-33)")
    r_fit = float(np.corrcoef(df["predicted_wins"], df["actual_wins"])[0, 1])
    mae_fit = float(np.mean(np.abs(df["error"])))
    print(f"  Pearson(predicted, actual): {r_fit:+.3f}")
    print(f"  Mean absolute error:  {mae_fit:.2f} wins per team")

    print(f"\n━━━━━ With textbook defaults (replacement=17, pts_per_win=32) ━━━━━")
    r_def = float(np.corrcoef(df["pred_default"], df["actual_wins"])[0, 1])
    mae_def = float(np.mean(np.abs(df["error_default"])))
    print(f"  Pearson: {r_def:+.3f}   MAE: {mae_def:.2f} wins")

    # Per-team table (worst errors first)
    # Try to resolve team tricodes from schedule
    tri_lookup = {}
    sched = json.loads((APP_PUBLIC / f"league_schedule-{season}.json").read_text())
    for tid_s, tinfo in sched["schedules_by_team"].items():
        tri_lookup[int(tid_s)] = tinfo.get("team_tricode", "?")
    df["tri"] = df["team_id"].map(tri_lookup)

    df_sorted = df.sort_values("error", key=lambda x: x.abs(), ascending=False)
    print(f"\n━━━━━ Per-team fit (sorted by abs error, worst first) ━━━━━")
    print(f"{'TRI':<5} {'actual':<8} {'pred(fit)':<10} {'err':<7} {'pred(def)':<10} {'err(def)':<9} {'games':<6}")
    for _, r in df_sorted.iterrows():
        print(f"{r['tri']:<5} {int(r['actual_wins']):<8} "
              f"{r['predicted_wins']:>9.1f} {r['error']:+6.1f}   "
              f"{r['pred_default']:>9.1f} {r['error_default']:+7.1f}   {int(r['total_games']):<6}")

    # Sum sanity: total wins across league should equal total games / 2 (approximately)
    total_actual = df["actual_wins"].sum()
    total_pred_fit = df["predicted_wins"].sum()
    total_pred_def = df["pred_default"].sum()
    print(f"\n[hWins] League totals — actual: {int(total_actual)}, "
          f"predicted (fit): {total_pred_fit:.1f}, predicted (default): {total_pred_def:.1f}")
    print(f"[hWins] done.")


if __name__ == "__main__":
    main()
