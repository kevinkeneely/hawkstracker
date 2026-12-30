"""Coordinate-descent sweep: tune alpha_off then alpha_def separately.

Adapted from external reviewer's tune_decoupled_alphas, simplified to work
with our current (pre-luck-adjustment) architecture. Uses Pearson vs EPM
as the scoring metric (EPM is our external held-out reference).

Stage 1: fix alpha_def=2500 (current baseline), sweep alpha_off.
Stage 2: fix alpha_off at Stage 1 winner, sweep alpha_def.

Dec 30 2026 Night 2 / Session 7 kickoff.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline.nba_split_prior_rapm import fit_split_prior_rapm_multiyear
from scripts.validate_him_v2_vs_epm import parse_dt_paste, norm_name


def _measure(stints, player_games, names, mp_total, dt_df, alpha_off, alpha_def, min_mp):
    v = fit_split_prior_rapm_multiyear(
        stints, player_games,
        alpha_off=alpha_off, alpha_def=alpha_def,
        half_life_days=30.0, hca_prior=1.25,
        use_leverage="w_lev" in stints.columns,
    )
    ratings = {int(r.player_id): (r.total_impact, r.o_impact, r.d_impact)
               for r in v.itertuples()}
    rows = []
    for _, er in dt_df.iterrows():
        n = er["norm_name"]
        pid = None
        for p, nm in names.items():
            if norm_name(nm) == n:
                pid = p
                break
        if pid is None or pid not in ratings:
            continue
        mp = mp_total.get(pid, 0)
        if mp < min_mp:
            continue
        tot, o, d = ratings[pid]
        rows.append({"epm_tot": er["epm"], "epm_o": er["o_epm"], "epm_d": er["d_epm"],
                     "him_tot": tot, "him_o": o, "him_d": d})
    df = pd.DataFrame(rows)
    return {
        "pearson_tot": float(df["epm_tot"].corr(df["him_tot"])),
        "pearson_off": float(df["epm_o"].corr(df["him_o"])),
        "pearson_def": float(df["epm_d"].corr(df["him_d"])),
        "n": len(df),
    }


def run(season, paste_path, min_mp, alphas_off, alphas_def, baseline_alpha_def):
    sp = Path(f"app/public/stints-{season}.json")
    pp = Path(f"app/public/player_games-{season}.json")
    stints = pd.DataFrame(json.loads(sp.read_text())["stints"])
    pg_rows = json.loads(pp.read_text())["rows"]
    player_games = pd.DataFrame(pg_rows)
    names = {r["player_id"]: r.get("player_name") or str(r["player_id"]) for r in pg_rows}
    mp_total = player_games.groupby("player_id")["mp"].sum()
    dt = parse_dt_paste(paste_path.expanduser())
    print(f"[sweep] loaded {len(stints):,} stints, {len(dt)} EPM players")
    print()

    # ━━━ Stage 1: sweep alpha_off, fix alpha_def = baseline ━━━
    print(f"━━━ Stage 1: alpha_def fixed at {baseline_alpha_def}, sweeping alpha_off ━━━")
    stage1 = []
    for a_off in alphas_off:
        print(f"  alpha_off={a_off}... ", end="", flush=True)
        r = _measure(stints, player_games, names, mp_total, dt, a_off, baseline_alpha_def, min_mp)
        r["alpha_off"] = a_off
        r["alpha_def"] = baseline_alpha_def
        stage1.append(r)
        print(f"tot=+{r['pearson_tot']:.4f}  off=+{r['pearson_off']:.4f}  def=+{r['pearson_def']:.4f}")
    df1 = pd.DataFrame(stage1).sort_values("pearson_tot", ascending=False).reset_index(drop=True)
    print()
    print("Stage 1 table (sorted by pearson_tot):")
    print(df1.to_string(index=False))
    best_a_off = float(df1.loc[0, "alpha_off"])
    print(f"\n★ Stage 1 winner: alpha_off = {best_a_off}")
    print()

    # ━━━ Stage 2: fix alpha_off at Stage 1 winner, sweep alpha_def ━━━
    print(f"━━━ Stage 2: alpha_off fixed at {best_a_off}, sweeping alpha_def ━━━")
    stage2 = []
    for a_def in alphas_def:
        print(f"  alpha_def={a_def}... ", end="", flush=True)
        r = _measure(stints, player_games, names, mp_total, dt, best_a_off, a_def, min_mp)
        r["alpha_off"] = best_a_off
        r["alpha_def"] = a_def
        stage2.append(r)
        print(f"tot=+{r['pearson_tot']:.4f}  off=+{r['pearson_off']:.4f}  def=+{r['pearson_def']:.4f}")
    df2 = pd.DataFrame(stage2).sort_values("pearson_tot", ascending=False).reset_index(drop=True)
    print()
    print("Stage 2 table (sorted by pearson_tot):")
    print(df2.to_string(index=False))
    best_a_def = float(df2.loc[0, "alpha_def"])
    print(f"\n★ Final winner: alpha_off={best_a_off}, alpha_def={best_a_def}")
    best = df2.iloc[0]
    print(f"  Pearson tot=+{best['pearson_tot']:.4f}  off=+{best['pearson_off']:.4f}  def=+{best['pearson_def']:.4f}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--season", default="2026-27")
    ap.add_argument("--paste", required=True)
    ap.add_argument("--min-mp", type=int, default=300)
    ap.add_argument("--alphas-off", type=float, nargs="+", default=[2500.0, 5000.0, 8000.0])
    ap.add_argument("--alphas-def", type=float, nargs="+", default=[6000.0, 10000.0, 15000.0])
    ap.add_argument("--baseline-alpha-def", type=float, default=2500.0,
                    help="Fixed alpha_def during Stage 1 sweep of alpha_off")
    args = ap.parse_args()
    run(args.season, Path(args.paste), args.min_mp, args.alphas_off, args.alphas_def,
        args.baseline_alpha_def)
