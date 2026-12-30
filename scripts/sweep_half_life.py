"""
One-off: sweep half_life_days in fit_split_prior_rapm_multiyear to find
the value that maximizes Pearson vs EPM. Reviewer's CV on synthetic data
picked 270d (vs our 540d default) — this is the real-data equivalent
using our actual EPM benchmark.

Dec 29, 2026 Night 1: half-life CV retune for HIM v3.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline.nba_split_prior_rapm import fit_split_prior_rapm_multiyear
from scripts.validate_him_v2_vs_epm import parse_dt_paste, norm_name


def run(season: str, paste_path: Path, half_lives: list[float], min_mp: int = 300):
    # Load data
    sp = Path(f"app/public/stints-{season}.json")
    pp = Path(f"app/public/player_games-{season}.json")
    stints = pd.DataFrame(json.loads(sp.read_text())["stints"])
    pg_rows = json.loads(pp.read_text())["rows"]
    player_games = pd.DataFrame(pg_rows)
    names_map = {r["player_id"]: r.get("player_name") or str(r["player_id"]) for r in pg_rows}
    mp_total = player_games.groupby("player_id")["mp"].sum().rename("mp_total")
    use_lev = "w_lev" in stints.columns

    # Parse EPM benchmark
    dt = parse_dt_paste(paste_path.expanduser())
    print(f"[half-life-sweep] loaded {len(stints):,} stints, {len(dt)} EPM players")
    print(f"[half-life-sweep] use_leverage={use_lev}")
    print(f"[half-life-sweep] sweeping half_lives: {half_lives}")
    print()

    results = []
    for hl in half_lives:
        print(f"  fitting half_life={hl}d...", end=" ", flush=True)
        v = fit_split_prior_rapm_multiyear(
            stints, player_games,
            alpha=2500.0, half_life_days=hl, hca_prior=1.25,
            use_leverage=use_lev,
        )
        # Build a dict: pid -> (tot, o, d)
        ratings = {int(r.player_id): (r.total_impact, r.o_impact, r.d_impact)
                   for r in v.itertuples()}

        # Correlate with EPM
        rows = []
        for _, er in dt.iterrows():
            n = er["norm_name"]
            # Find player_id by normalized name
            pid_match = None
            for pid, name in names_map.items():
                if norm_name(name) == n:
                    pid_match = pid
                    break
            if pid_match is None or pid_match not in ratings:
                continue
            mp = mp_total.get(pid_match, 0)
            if mp < min_mp:
                continue
            tot, o, d = ratings[pid_match]
            rows.append({"epm_tot": er["epm"], "epm_o": er["o_epm"], "epm_d": er["d_epm"],
                         "him_tot": tot, "him_o": o, "him_d": d})
        df = pd.DataFrame(rows)
        r_tot = float(df["epm_tot"].corr(df["him_tot"]))
        r_off = float(df["epm_o"].corr(df["him_o"]))
        r_def = float(df["epm_d"].corr(df["him_d"]))
        results.append({"half_life": hl, "pearson_tot": r_tot, "pearson_off": r_off,
                        "pearson_def": r_def, "n": len(df)})
        print(f"tot={r_tot:+.4f}  off={r_off:+.4f}  def={r_def:+.4f}  (N={len(df)})")

    print()
    print("━━━ HALF-LIFE SWEEP RESULTS (sorted by pearson_tot) ━━━")
    results_df = pd.DataFrame(results).sort_values("pearson_tot", ascending=False).reset_index(drop=True)
    print(results_df.to_string(index=False))
    best = results_df.iloc[0]
    print(f"\n★ BEST: half_life={best['half_life']}d  →  tot={best['pearson_tot']:+.4f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", default="2026-27")
    parser.add_argument("--paste", required=True)
    parser.add_argument("--min-mp", type=int, default=300)
    parser.add_argument("--half-lives", type=float, nargs="+",
                        default=[180.0, 270.0, 365.0, 540.0, 720.0])
    args = parser.parse_args()
    run(args.season, Path(args.paste), args.half_lives, args.min_mp)
