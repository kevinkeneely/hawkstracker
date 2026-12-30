"""
HIM v1 (single-season) vs HIM v2 (multi-year SPM prior) vs EPM.

Runs both HIM configurations against the same current-season stints, joins
to the Dunks & Threes EPM paste, and prints Pearson/Spearman correlations +
benchmark players + top-10s for each config.

Usage:
    # First make sure you've run: python3 -m pipeline.build_multiyear_spm
    python3 -m scripts.validate_him_v2_vs_epm \
        --paste ~/Projects/hawkstracker/data/third-party/dt_epm_combined.txt
"""
import argparse
import json
import sys
import time
from pathlib import Path

import pandas as pd

from pipeline.config import SEASON as DEFAULT_SEASON
from pipeline.nba_split_prior_rapm import (
    fit_split_prior_rapm,
    fit_split_prior_rapm_multiyear,
)
from scripts.validate_him_vs_epm import parse_dt_paste, norm_name

APP_PUBLIC = Path("app/public")

BENCHMARK = [
    "Victor Wembanyama",
    "Stephen Curry",
    "Luka Dončić",
    "Giannis Antetokounmpo",
    "Shai Gilgeous-Alexander",
    "Nikola Jokić",
    "Jalen Brunson",
    "Jayson Tatum",
    "Kevin Durant",
    "Donovan Mitchell",
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", default=DEFAULT_SEASON)
    ap.add_argument("--paste", required=True)
    ap.add_argument("--min-mp", type=int, default=300)
    ap.add_argument("--alpha", type=float, default=2500.0)
    ap.add_argument("--base-rapm-alpha", type=float, default=4000.0)
    # Session 8: variant comparison. --extra may be repeated. Each "LABEL:spm_off_path:spm_def_path"
    # adds a v2 fit using those saved joblibs under the given label.
    ap.add_argument("--extra", action="append", default=[],
                    help='Extra v2 variant: "LABEL:spm_off_path:spm_def_path" (may repeat)')
    args = ap.parse_args()
    season = args.season

    # Load data once
    sp = APP_PUBLIC / f"stints-{season}.json"
    pp = APP_PUBLIC / f"player_games-{season}.json"
    stints = pd.DataFrame(json.loads(sp.read_text())["stints"])
    pg_rows = json.loads(pp.read_text())["rows"]
    player_games = pd.DataFrame(pg_rows)
    names_map = {r["player_id"]: r.get("player_name") or str(r["player_id"]) for r in pg_rows}
    mp_total = player_games.groupby("player_id")["mp"].sum().rename("mp_total")
    use_lev = "w_lev" in stints.columns

    # Parse DT EPM
    dt = parse_dt_paste(Path(args.paste).expanduser())
    print(f"\n[v1-v2] loaded {len(stints):,} stints, {len(dt)} EPM players (ranks {int(dt['rank_dt'].min())}-{int(dt['rank_dt'].max())})")
    print(f"[v1-v2] use_leverage={use_lev}")

    bench_norm = {norm_name(n): n for n in BENCHMARK}
    bench_epm = {}
    for _, r in dt.iterrows():
        if r["norm_name"] in bench_norm:
            bench_epm[r["norm_name"]] = {"total": r["epm"], "o": r["o_epm"], "d": r["d_epm"]}

    def _report(ratings, label):
        ratings = ratings.copy()
        ratings["name"] = ratings["player_id"].map(names_map)
        ratings["norm_name"] = ratings["name"].apply(norm_name)
        ratings = ratings.merge(mp_total, on="player_id", how="left")

        # Benchmarks
        print(f"\n━━━━━ {label} — benchmark players ━━━━━")
        for nn, disp in bench_norm.items():
            row = ratings.loc[ratings["norm_name"] == nn]
            if row.empty:
                continue
            r = row.iloc[0]
            epm = bench_epm.get(nn, {})
            if not epm:
                continue
            print(f"  {disp:<24s}  tot EPM {epm['total']:+5.2f} / HIM {r['total_impact']:+5.2f}  "
                  f"off {epm['o']:+5.2f} / {r['o_impact']:+5.2f}  "
                  f"def {epm['d']:+5.2f} / {r['d_impact']:+5.2f}")

        # Top 10 by HIM
        rot = ratings.loc[ratings["mp_total"] >= args.min_mp]
        print(f"\n  Top 10 by HIM total_impact ({label}):")
        for _, r in rot.nlargest(10, "total_impact").iterrows():
            src = f" [{r.get('prior_source','-')}]" if "prior_source" in r.index else ""
            print(f"    {r['name']:<24s}  {r['total_impact']:+5.2f} (off {r['o_impact']:+5.2f}, def {r['d_impact']:+5.2f}){src}")

        # Correlations vs EPM
        merged = ratings.merge(dt, on="norm_name", how="inner", suffixes=("_him", "_dt"))
        merged = merged.loc[merged["mp_total"] >= args.min_mp]
        r_tot = merged["total_impact"].corr(merged["epm"])
        r_sp  = merged["total_impact"].corr(merged["epm"], method="spearman")
        r_off = merged["o_impact"].corr(merged["o_epm"])
        r_def = merged["d_impact"].corr(merged["d_epm"])
        print(f"\n  Correlations vs EPM (N={len(merged)}):  "
              f"total P={r_tot:+.3f} S={r_sp:+.3f}  off={r_off:+.3f}  def={r_def:+.3f}")
        him_max = rot["total_impact"].max()
        him_min = rot["total_impact"].min()
        print(f"  HIM range (rotation): [{him_min:+.2f}, {him_max:+.2f}]")
        return {
            "label": label, "pearson_tot": r_tot, "spearman_tot": r_sp,
            "pearson_off": r_off, "pearson_def": r_def,
            "him_max": him_max, "him_min": him_min,
        }

    # v1: single-season SPM
    print(f"\n━━━━━ FITTING HIM v1 (single-season SPM) ━━━━━")
    t0 = time.time()
    v1 = fit_split_prior_rapm(
        stints, player_games,
        alpha=args.alpha, base_rapm_alpha=args.base_rapm_alpha,
        half_life_days=30.0,  # HIM v3 Night 1: CV-tuned default
        spm_alpha=25.0,
        hca_prior=1.25,
        use_leverage=use_lev,
    )
    print(f"  ✓ v1 fit in {time.time()-t0:.1f}s")
    r_v1 = _report(v1, "HIM v1")

    # v2: multi-year SPM prior
    print(f"\n━━━━━ FITTING HIM v2 (multi-year SPM prior) ━━━━━")
    t0 = time.time()
    try:
        v2 = fit_split_prior_rapm_multiyear(
            stints, player_games,
            alpha=args.alpha,
            alpha_off=12000.0,  # HIM v3 Night 2: reviewer-picked via sweep
            alpha_def=10000.0,
            half_life_days=30.0,  # HIM v3 Night 1: CV-tuned default
            hca_prior=1.25,
            use_leverage=use_lev,
        )
    except FileNotFoundError as e:
        print(f"\nERROR: {e}")
        print("Run `python3 -m pipeline.build_multiyear_spm` first.")
        sys.exit(1)
    print(f"  ✓ v2 fit in {time.time()-t0:.1f}s")
    r_v2 = _report(v2, "HIM v2 (prod)")

    # Session 8: fit extra variants supplied via --extra LABEL:spm_off_path:spm_def_path
    variant_reports = []  # [(label, r)]
    for extra in args.extra:
        try:
            label, off_path, def_path = extra.split(":", 2)
        except ValueError:
            print(f"\n[extra] skipping malformed --extra {extra!r} (expected LABEL:OFF_PATH:DEF_PATH)")
            continue
        print(f"\n━━━━━ FITTING HIM v2 variant: {label} ━━━━━")
        print(f"  spm_off_path = {off_path}")
        print(f"  spm_def_path = {def_path}")
        t0 = time.time()
        try:
            v_extra = fit_split_prior_rapm_multiyear(
                stints, player_games,
                spm_off_path=off_path,
                spm_def_path=def_path,
                alpha=args.alpha,
                alpha_off=12000.0,
                alpha_def=10000.0,
                half_life_days=30.0,
                hca_prior=1.25,
                use_leverage=use_lev,
            )
        except Exception as e:
            print(f"  ERROR fitting {label}: {e}")
            continue
        print(f"  ✓ {label} fit in {time.time()-t0:.1f}s")
        r_extra = _report(v_extra, f"HIM v2 {label}")
        variant_reports.append((label, r_extra))

    # Head-to-head (4-way when extras provided)
    print(f"\n━━━━━ HEAD-TO-HEAD ━━━━━")
    all_variants = [("v1", r_v1), ("prod", r_v2)] + variant_reports
    header = "  Metric         " + "".join(f"{lbl:>12s}" for lbl, _ in all_variants)
    print(header)
    for key, pretty in [
        ("pearson_tot",  "Pearson tot "),
        ("spearman_tot", "Spearman tot"),
        ("pearson_off",  "Pearson off "),
        ("pearson_def",  "Pearson def "),
        ("him_max",      "HIM max     "),
        ("him_min",      "HIM min     "),
    ]:
        row = f"  {pretty}  "
        for _, r in all_variants:
            row += f"{r[key]:+11.3f} "
        print(row)
    # Deltas vs prod for Pearson/Spearman
    if variant_reports:
        print(f"\n  Δ vs prod:")
        for key, pretty in [
            ("pearson_tot",  "Pearson tot "),
            ("pearson_off",  "Pearson off "),
            ("pearson_def",  "Pearson def "),
        ]:
            prod_v = r_v2[key]
            row = f"  {pretty}  "
            for lbl, r in variant_reports:
                row += f"{lbl}: {r[key] - prod_v:+7.3f}   "
            print(row)


if __name__ == "__main__":
    main()
