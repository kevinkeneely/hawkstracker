"""
Alpha sweep for HIM v2 — same sweep we did for v1, now on the multi-year-
prior version. Hypothesis: lower alpha should HELP v2 (unlike v1 where it
hurt), because the stronger prior provides the structure Ridge used to
need to regularize toward.

Usage:
    python3 -m scripts.validate_him_v2_alpha_sweep \
        --paste ~/Projects/hawkstracker/data/third-party/dt_epm_combined.txt
"""
import argparse
import json
import sys
import time
from pathlib import Path

import pandas as pd

from pipeline.config import SEASON as DEFAULT_SEASON
from pipeline.nba_split_prior_rapm import fit_split_prior_rapm_multiyear
from scripts.validate_him_vs_epm import parse_dt_paste, norm_name

APP_PUBLIC = Path("app/public")

# (label, alpha) pairs — base_rapm_alpha doesn't apply to v2 (it's set at
# training time via build_multiyear_spm). We only sweep the final Ridge alpha.
CONFIGS = [
    ("baseline",       2500.0),
    ("lower_40%",      1500.0),
    ("lower_30%",       750.0),
    ("aggressive",      500.0),
    ("very_aggressive", 250.0),
]

BENCHMARK = [
    "Victor Wembanyama", "Stephen Curry", "Luka Dončić",
    "Giannis Antetokounmpo", "Shai Gilgeous-Alexander",
    "Nikola Jokić", "Jalen Brunson", "Jayson Tatum",
    "Kevin Durant", "Donovan Mitchell",
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", default=DEFAULT_SEASON)
    ap.add_argument("--paste", required=True)
    ap.add_argument("--min-mp", type=int, default=300)
    args = ap.parse_args()
    season = args.season

    sp = APP_PUBLIC / f"stints-{season}.json"
    pp = APP_PUBLIC / f"player_games-{season}.json"
    stints = pd.DataFrame(json.loads(sp.read_text())["stints"])
    pg_rows = json.loads(pp.read_text())["rows"]
    player_games = pd.DataFrame(pg_rows)
    names_map = {r["player_id"]: r.get("player_name") or str(r["player_id"]) for r in pg_rows}
    mp_total = player_games.groupby("player_id")["mp"].sum().rename("mp_total")
    use_lev = "w_lev" in stints.columns

    dt = parse_dt_paste(Path(args.paste).expanduser())
    bench_norm = {norm_name(n): n for n in BENCHMARK}
    bench_epm = {norm_name(n): {"total": r["epm"], "o": r["o_epm"], "d": r["d_epm"]}
                 for _, r in dt.iterrows() if norm_name(r["name"]) in bench_norm
                 for n in [r["name"]]}

    print(f"\n[v2-sweep] {len(stints):,} stints, {len(dt)} EPM players (ranks {int(dt['rank_dt'].min())}-{int(dt['rank_dt'].max())}), use_leverage={use_lev}\n")

    summary = []
    for label, alpha in CONFIGS:
        print(f"━━━━━ v2 {label}: alpha={alpha} ━━━━━")
        t0 = time.time()
        ratings = fit_split_prior_rapm_multiyear(
            stints, player_games,
            alpha=alpha, half_life_days=540.0, hca_prior=1.25,
            use_leverage=use_lev,
        )
        print(f"  Fit in {time.time()-t0:.1f}s.")
        ratings["name"] = ratings["player_id"].map(names_map)
        ratings["norm_name"] = ratings["name"].apply(norm_name)
        ratings = ratings.merge(mp_total, on="player_id", how="left")

        # Benchmarks
        print(f"  Benchmark players (EPM vs HIM v2):")
        for nn, disp in bench_norm.items():
            row = ratings.loc[ratings["norm_name"] == nn]
            if row.empty:
                continue
            r = row.iloc[0]
            epm = bench_epm.get(nn, {})
            if not epm:
                continue
            print(f"    {disp:<24s}  "
                  f"tot EPM {epm['total']:+5.2f} / HIM {r['total_impact']:+5.2f}   "
                  f"off {epm['o']:+5.2f} / {r['o_impact']:+5.2f}   "
                  f"def {epm['d']:+5.2f} / {r['d_impact']:+5.2f}")

        rot = ratings.loc[ratings["mp_total"] >= args.min_mp]
        print(f"  Top 10 by HIM v2 total_impact:")
        for _, r in rot.nlargest(10, "total_impact").iterrows():
            src = f" [{r.get('prior_source','-')}]" if "prior_source" in r.index else ""
            print(f"    {r['name']:<24s}  {r['total_impact']:+5.2f} (off {r['o_impact']:+5.2f}, def {r['d_impact']:+5.2f}){src}")

        # Correlations
        merged = ratings.merge(dt, on="norm_name", how="inner", suffixes=("_him", "_dt"))
        merged = merged.loc[merged["mp_total"] >= args.min_mp]
        r_tot = merged["total_impact"].corr(merged["epm"])
        r_sp  = merged["total_impact"].corr(merged["epm"], method="spearman")
        r_off = merged["o_impact"].corr(merged["o_epm"])
        r_def = merged["d_impact"].corr(merged["d_epm"])
        him_max = rot["total_impact"].max()
        him_min = rot["total_impact"].min()
        print(f"  Correlations (N={len(merged)}):  total P={r_tot:+.3f} S={r_sp:+.3f}  off={r_off:+.3f}  def={r_def:+.3f}")
        print(f"  HIM range (rotation): [{him_min:+.2f}, {him_max:+.2f}]\n")

        summary.append({
            "config": label, "alpha": alpha,
            "pearson_tot": r_tot, "spearman_tot": r_sp,
            "pearson_off": r_off, "pearson_def": r_def,
            "him_max": him_max, "him_min": him_min,
        })

    print("━━━━━ SUMMARY (v2 with varying alpha) ━━━━━")
    print(f"  Reference v1 baseline (alpha=2500, single-season SPM): P_tot=+0.477, P_off=+0.394, P_def=+0.603")
    s = pd.DataFrame(summary)
    print(s.to_string(index=False, float_format=lambda x: f"{x:+.3f}" if isinstance(x, float) and abs(x) < 10 else f"{x:.0f}"))


if __name__ == "__main__":
    main()
