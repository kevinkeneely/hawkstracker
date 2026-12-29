"""
Alpha sweep for HIM v1 — test whether lowering Ridge regularization
unflattens the top of the leaderboard (fixes offense compression).

For each (base_rapm_alpha, alpha) pair, fit HIM, compare to EPM, print:
  - Pearson/Spearman on total, offense, defense
  - HIM scores for 5 EPM-elite benchmark players (Wemby, Curry, Luka, Giannis, SGA)
  - HIM top-10 list (to check if stars actually pop up to the top)

Usage:
    python3 -m scripts.validate_him_alpha_sweep \
        --paste ~/Projects/hawkstracker/data/third-party/dt_epm_combined.txt
"""
import argparse
import json
import re
import sys
import time
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline.config import SEASON as DEFAULT_SEASON
from pipeline.nba_split_prior_rapm import fit_split_prior_rapm
from scripts.validate_him_vs_epm import parse_dt_paste, norm_name  # reuse

APP_PUBLIC = Path("app/public")

# (base_rapm_alpha, alpha) configurations to sweep.
# baseline matches the current default in nba_split_prior_rapm.py
CONFIGS = [
    ("baseline",       4000.0, 2500.0),
    ("lower_both_40%", 2500.0, 1500.0),
    ("lower_both_25%", 1500.0,  750.0),
    ("aggressive",     1000.0,  500.0),
]

BENCHMARK_PLAYERS = [
    "Victor Wembanyama",
    "Stephen Curry",
    "Luka Dončić",
    "Giannis Antetokounmpo",
    "Shai Gilgeous-Alexander",
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", default=DEFAULT_SEASON)
    ap.add_argument("--paste", required=True)
    ap.add_argument("--min-mp", type=int, default=300)
    args = ap.parse_args()

    # Load data once
    sp = APP_PUBLIC / f"stints-{args.season}.json"
    pp = APP_PUBLIC / f"player_games-{args.season}.json"
    stints = pd.DataFrame(json.loads(sp.read_text())["stints"])
    pg_rows = json.loads(pp.read_text())["rows"]
    player_games = pd.DataFrame(pg_rows)
    names_map = {r["player_id"]: r.get("player_name") or str(r["player_id"]) for r in pg_rows}
    mp_total = player_games.groupby("player_id")["mp"].sum().rename("mp_total")
    use_lev = "w_lev" in stints.columns

    # Parse EPM paste
    dt = parse_dt_paste(Path(args.paste).expanduser())
    print(f"[sweep] loaded {len(stints):,} stints, {len(dt)} EPM players (ranks {int(dt['rank_dt'].min())}-{int(dt['rank_dt'].max())})")
    print(f"[sweep] use_leverage={use_lev}")
    print()

    # Benchmark norm names for lookup
    bench_norm = {norm_name(n): n for n in BENCHMARK_PLAYERS}
    # Pull EPM reference values for the benchmarks
    bench_epm = {}
    for _, r in dt.iterrows():
        nn = r["norm_name"]
        if nn in bench_norm:
            bench_epm[nn] = {"total": r["epm"], "o": r["o_epm"], "d": r["d_epm"]}

    summary_rows = []

    for label, base_a, alpha in CONFIGS:
        print(f"━━━━━ {label}: base_rapm_alpha={base_a}  alpha={alpha} ━━━━━")
        t0 = time.time()
        ratings = fit_split_prior_rapm(
            stints, player_games,
            alpha=alpha,
            base_rapm_alpha=base_a,
            half_life_days=540.0,   # unchanged for apples-to-apples
            spm_alpha=25.0,
            hca_prior=1.25,
            use_leverage=use_lev,
        )
        ratings["name"] = ratings["player_id"].map(names_map)
        ratings["norm_name"] = ratings["name"].apply(norm_name)

        # Benchmark table
        print(f"  Fit in {time.time()-t0:.1f}s. Benchmark players (EPM vs HIM):")
        for nn, disp in bench_norm.items():
            row = ratings.loc[ratings["norm_name"] == nn]
            if row.empty:
                continue
            him_tot = row["total_impact"].iloc[0]
            him_o = row["o_impact"].iloc[0]
            him_d = row["d_impact"].iloc[0]
            epm = bench_epm.get(nn, {})
            if not epm:
                continue
            print(f"    {disp:<24s}  "
                  f"tot EPM {epm['total']:+5.2f} / HIM {him_tot:+5.2f}   "
                  f"off {epm['o']:+5.2f} / {him_o:+5.2f}   "
                  f"def {epm['d']:+5.2f} / {him_d:+5.2f}")

        # Top 10 by HIM
        ratings_r = ratings.merge(mp_total, on="player_id", how="left")
        top10 = ratings_r.loc[ratings_r["mp_total"] >= args.min_mp].nlargest(10, "total_impact")
        print(f"  Top 10 by HIM total_impact:")
        for _, r in top10.iterrows():
            print(f"    {r['name']:<24s}  {r['total_impact']:+5.2f} (off {r['o_impact']:+5.2f}, def {r['d_impact']:+5.2f})")

        # Correlations vs EPM
        merged = ratings.merge(dt, on="norm_name", how="inner", suffixes=("_him", "_dt"))
        merged = merged.merge(mp_total, on="player_id", how="left")
        rot = merged.loc[merged["mp_total"] >= args.min_mp]
        r_tot = rot["total_impact"].corr(rot["epm"])
        r_sp  = rot["total_impact"].corr(rot["epm"], method="spearman")
        r_off = rot["o_impact"].corr(rot["o_epm"])
        r_def = rot["d_impact"].corr(rot["d_epm"])
        him_max = ratings_r.loc[ratings_r["mp_total"] >= args.min_mp, "total_impact"].max()
        him_min = ratings_r.loc[ratings_r["mp_total"] >= args.min_mp, "total_impact"].min()
        print(f"  Correlations (N={len(rot)}):  total P={r_tot:+.3f} S={r_sp:+.3f}   off={r_off:+.3f}   def={r_def:+.3f}")
        print(f"  HIM range (rotation): [{him_min:+.2f}, {him_max:+.2f}]")
        print()

        summary_rows.append({
            "config": label, "base_a": base_a, "alpha": alpha,
            "pearson_tot": r_tot, "spearman_tot": r_sp,
            "pearson_off": r_off, "pearson_def": r_def,
            "him_max": him_max, "him_min": him_min,
        })

    # Final comparison table
    print("━━━━━ SUMMARY ━━━━━")
    s = pd.DataFrame(summary_rows)
    print(s.to_string(index=False, float_format=lambda x: f"{x:+.3f}" if isinstance(x, float) and abs(x) < 10 else f"{x:.0f}"))


if __name__ == "__main__":
    main()
