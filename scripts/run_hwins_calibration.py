"""Session 8 ship step 2: run reviewer's fit_hwins_calibration against prod HIM.

Loads current prod HIM ratings from app/public/him-2026-27.json, loads actual
team wins derived from player_games, and runs fit_hwins_calibration in two modes:
  1. With actual team wins (zero-intercept OLS fit, gives real pts_per_win)
  2. Without actual team wins (league-sum conservation; useful as cross-check)

Prints REPLACEMENT_LEVEL, pts_per_win, team-sum MAE, and league win total for
both modes, then shows the predicted vs actual team wins table.
"""
import json
import numpy as np
import pandas as pd
from scripts.session8_helpers import fit_hwins_calibration

# Load prod HIM ratings
him_doc = json.load(open("app/public/him-2026-27.json"))
players = him_doc["players"]
print(f"Loaded {len(players)} players from him-2026-27.json")
print(f"Current fitted_params: pts_per_win={him_doc['fitted_params']['pts_per_win']}, "
      f"replacement_level={him_doc['fitted_params']['replacement_level']}")

df = pd.DataFrame([{
    "player_id": p["player_id"],
    "player_name": p.get("player_name"),
    "team": p.get("team_tricode"),
    "mp": p.get("mp_total", 0),
    "poss": p.get("poss_total", 0),
    "total_impact": p.get("him_tot", 0),
    "him_off": p.get("him_off", 0),
    "him_def": p.get("him_def", 0),
    "hWins_current": p.get("hWins", 0),
} for p in players])
df = df.loc[df["team"].notna() & (df["team"] != "")].reset_index(drop=True)
print(f"After filtering to players with a team: {len(df)}")
print(f"\nCurrent league-sum hWins: {df['hWins_current'].sum():.1f}")

# Load actual team wins
team_wins = json.load(open("data/derived/team_wins_2026-27.json"))
total_actual_wins = sum(team_wins.values())
print(f"Actual team wins (2026-27 YTD): {total_actual_wins} across {len(team_wins)} teams")

# ─── Mode 1: with actual team wins ───
print("\n━━━━━ Mode 1: with actual team wins (zero-intercept OLS) ━━━━━")
repl_lvl_a, ppw_a, team_totals_a = fit_hwins_calibration(
    df, him_col="total_impact", poss_col="poss", team_col="team",
    actual_team_wins=team_wins,
    min_rotation_mp=200.0, repl_quantile=0.10,
)
# MAE vs actual
tt_a = team_totals_a.merge(pd.DataFrame(list(team_wins.items()), columns=["team", "actual"]), on="team")
mae_a = (tt_a["pred_hwins"] - tt_a["actual"]).abs().mean()
league_sum_a = tt_a["pred_hwins"].sum()
print(f"  REPLACEMENT_LEVEL : {repl_lvl_a:.3f}")
print(f"  pts_per_win       : {ppw_a:.3f}")
print(f"  Team-sum MAE      : {mae_a:.2f} wins")
print(f"  League sum (pred) : {league_sum_a:.1f}")
print(f"  League sum (act)  : {total_actual_wins}")

# ─── Mode 2: league-sum conservation ───
print("\n━━━━━ Mode 2: league-sum conservation (anchors to 1230 full-season wins) ━━━━━")
repl_lvl_b, ppw_b, team_totals_b = fit_hwins_calibration(
    df, him_col="total_impact", poss_col="poss", team_col="team",
    actual_team_wins=None,
    min_rotation_mp=200.0, repl_quantile=0.10,
)
tt_b = team_totals_b.merge(pd.DataFrame(list(team_wins.items()), columns=["team", "actual"]), on="team")
mae_b = (tt_b["pred_hwins"] - tt_b["actual"]).abs().mean()
league_sum_b = tt_b["pred_hwins"].sum()
print(f"  REPLACEMENT_LEVEL : {repl_lvl_b:.3f}")
print(f"  pts_per_win       : {ppw_b:.3f}")
print(f"  Team-sum MAE      : {mae_b:.2f} wins (vs partial-season actuals)")
print(f"  League sum (pred) : {league_sum_b:.1f} (anchored to 1230 full season)")

# ─── Head-to-head: current prod vs Mode 1 ───
print("\n━━━━━ Prod baseline vs Mode 1 calibration ━━━━━")
curr_ppw = him_doc["fitted_params"]["pts_per_win"]
curr_rl = him_doc["fitted_params"]["replacement_level"]
# Recompute current hWins using prod params for same formula
df["hWins_prod"] = (df["total_impact"] - curr_rl) * (df["poss"] / 100.0) / curr_ppw
tt_prod = df.groupby("team", as_index=False).agg(pred_hwins=("hWins_prod", "sum"))
tt_prod = tt_prod.merge(pd.DataFrame(list(team_wins.items()), columns=["team", "actual"]), on="team")
mae_prod = (tt_prod["pred_hwins"] - tt_prod["actual"]).abs().mean()
print(f"  prod:   REPL={curr_rl:+.3f}  pts_per_win={curr_ppw:.3f}  MAE={mae_prod:.2f}  league_sum={tt_prod['pred_hwins'].sum():.1f}")
print(f"  mode 1: REPL={repl_lvl_a:+.3f}  pts_per_win={ppw_a:.3f}  MAE={mae_a:.2f}  league_sum={league_sum_a:.1f}")

# ─── Team-by-team table (Mode 1) ───
print("\n━━━━━ Mode 1 team-by-team predicted vs actual ━━━━━")
tt_a = tt_a.sort_values("actual", ascending=False)
print(f"  {'Team':5s}  {'Actual':>7s}  {'Pred':>7s}  {'Diff':>7s}")
for _, r in tt_a.iterrows():
    print(f"  {r['team']:5s}  {int(r['actual']):>7d}  {r['pred_hwins']:>7.1f}  {r['pred_hwins']-r['actual']:>+7.1f}")
