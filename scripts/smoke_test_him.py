"""
Session 3 Step 2 — HIM v0 vs v1 (with leverage weighting) comparison.

v0 = baseline split prior-informed RAPM (no leverage)
v1 = v0 + per-stint leverage weighting on the final residual Ridge fit

Watches specifically for the role-player problem flagged after Step 1:
Cam Spencer, Landry Shamet, Neemias Queta, Walker Kessler (over-rated by v0)
and LaMelo Ball (mistakenly top-5 defense in v0). If leverage weighting is
doing its job, these names should recede toward the pack.

Usage:
    python3 -m scripts.smoke_test_him                  # current season
    python3 -m scripts.smoke_test_him --season 2025-26
    python3 -m scripts.smoke_test_him --v0-only        # skip v1 (fast)
"""
import argparse
import json
import sys
import time
from pathlib import Path

import pandas as pd

from pipeline.config import SEASON as DEFAULT_SEASON
from pipeline.nba_split_prior_rapm import fit_split_prior_rapm

APP_PUBLIC = Path("app/public")

# Names to spotlight across v0 → v1; the Dec 28 Step-1 smoke test flagged
# these as suspicious v0 outputs that leverage should recede.
WATCHLIST_OVERRATED = ["Cam Spencer", "Landry Shamet", "Neemias Queta", "Walker Kessler"]
WATCHLIST_MISRANKED_DEF = ["LaMelo Ball"]


def load_player_games(season: str) -> pd.DataFrame:
    path = APP_PUBLIC / f"player_games-{season}.json"
    if not path.exists():
        print(f"ERROR: {path} not found. Run build_player_games first.")
        sys.exit(1)
    d = json.loads(path.read_text())
    df = pd.DataFrame(d["rows"])
    print(f"  loaded {len(df):,} player-game rows from {path.name}")
    return df


def load_stints(season: str) -> pd.DataFrame:
    path = APP_PUBLIC / f"stints-{season}.json"
    if not path.exists():
        print(f"ERROR: {path} not found. Run build_stints first.")
        sys.exit(1)
    d = json.loads(path.read_text())
    df = pd.DataFrame(d["stints"])
    print(f"  loaded {len(df):,} stints from {path.name}")
    if "w_lev" in df.columns:
        full = (df["w_lev"] >= 0.999).sum()
        floor = (df["w_lev"] <= 0.151).sum()
        mid = len(df) - full - floor
        print(f"  w_lev present: {full:,} full ({100*full/len(df):.1f}%)  "
              f"{mid:,} mid ({100*mid/len(df):.1f}%)  "
              f"{floor:,} floor ({100*floor/len(df):.1f}%)")
    else:
        print(f"  w_lev NOT present — re-run pipeline.add_leverage first for v1 comparison")
    return df


def load_player_names(season: str) -> dict:
    pg_path = APP_PUBLIC / f"player_games-{season}.json"
    d = json.loads(pg_path.read_text())
    return {r["player_id"]: r.get("player_name") or str(r["player_id"])
            for r in d["rows"]}


def fit_and_decorate(stints, player_games, names, mp_total, use_leverage: bool, label: str):
    print(f"\n[{label}] fitting split prior-informed RAPM"
          f" (use_leverage={use_leverage})...")
    t0 = time.time()
    try:
        ratings = fit_split_prior_rapm(
            stints,
            player_games,
            alpha=2500.0,
            half_life_days=540.0,
            spm_alpha=25.0,
            base_rapm_alpha=4000.0,
            hca_prior=1.25,
            use_leverage=use_leverage,
        )
    except Exception as e:
        print(f"\n❌ FIT FAILED ({label}): {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
    elapsed = time.time() - t0
    print(f"  ✓ {label} fit completed in {elapsed:.1f}s")
    ratings["name"] = ratings["player_id"].map(names)
    ratings = ratings.merge(mp_total, on="player_id", how="left")
    # Rank within rotation players (>=300 MP)
    rotation_mask = ratings["mp_total"] >= 300
    ratings[f"rank_total_{label}"] = ratings["total_impact"].rank(ascending=False, method="min").astype("Int64")
    ratings[f"rank_off_{label}"] = ratings["o_impact"].rank(ascending=False, method="min").astype("Int64")
    ratings[f"rank_def_{label}"] = ratings["d_impact"].rank(ascending=False, method="min").astype("Int64")
    # Blank out ranks for non-rotation so top/bottom lists stay clean
    for col in [f"rank_total_{label}", f"rank_off_{label}", f"rank_def_{label}"]:
        ratings.loc[~rotation_mask, col] = pd.NA
    return ratings


def _pretty(df, cols):
    fmt = lambda x: f"{x:+.2f}" if isinstance(x, float) else str(x)
    return df[cols].to_string(index=False, float_format=lambda x: f"{x:+.2f}")


def spotlight_watchlist(merged: pd.DataFrame, has_v1: bool):
    """Print how watchlisted names moved from v0 → v1."""
    print(f"\n━━━━━ WATCHLIST: known v0 over-ranks → should recede in v1 ━━━━━")
    targets = WATCHLIST_OVERRATED + WATCHLIST_MISRANKED_DEF
    for name in targets:
        row = merged.loc[merged["name"] == name]
        if row.empty:
            print(f"  {name:<20s} (not found — maybe filtered or name mismatch)")
            continue
        r = row.iloc[0]
        v0_tot = r.get("total_impact_v0", float("nan"))
        v0_off = r.get("o_impact_v0", float("nan"))
        v0_def = r.get("d_impact_v0", float("nan"))
        v0_r_tot = r.get("rank_total_v0", "-")
        v0_r_off = r.get("rank_off_v0", "-")
        v0_r_def = r.get("rank_def_v0", "-")
        if has_v1:
            v1_tot = r.get("total_impact_v1", float("nan"))
            v1_off = r.get("o_impact_v1", float("nan"))
            v1_def = r.get("d_impact_v1", float("nan"))
            v1_r_tot = r.get("rank_total_v1", "-")
            v1_r_off = r.get("rank_off_v1", "-")
            v1_r_def = r.get("rank_def_v1", "-")
            print(f"  {name:<20s}  tot v0={v0_tot:+.2f}(#{v0_r_tot}) → v1={v1_tot:+.2f}(#{v1_r_tot})   "
                  f"off v0={v0_off:+.2f}(#{v0_r_off}) → v1={v1_off:+.2f}(#{v1_r_off})   "
                  f"def v0={v0_def:+.2f}(#{v0_r_def}) → v1={v1_def:+.2f}(#{v1_r_def})")
        else:
            print(f"  {name:<20s}  tot v0={v0_tot:+.2f}(#{v0_r_tot})   "
                  f"off v0={v0_off:+.2f}(#{v0_r_off})   def v0={v0_def:+.2f}(#{v0_r_def})")


def biggest_rank_changes(merged: pd.DataFrame):
    """Rotation players (both ranks present); 10 biggest ups and 10 biggest downs."""
    both = merged.dropna(subset=["rank_total_v0", "rank_total_v1"]).copy()
    both["rank_delta"] = both["rank_total_v0"].astype(int) - both["rank_total_v1"].astype(int)
    both["abs_delta"] = both["rank_delta"].abs()

    print(f"\n━━━━━ Biggest RISERS (v0 → v1; positive delta = climbed) ━━━━━")
    risers = both.nlargest(10, "rank_delta")
    for _, r in risers.iterrows():
        print(f"  {r['name']:<22s}  v0 #{int(r['rank_total_v0']):>4d}  →  v1 #{int(r['rank_total_v1']):>4d}  "
              f"(Δ={int(r['rank_delta']):+d})   "
              f"v0 tot={r['total_impact_v0']:+.2f}  v1 tot={r['total_impact_v1']:+.2f}")

    print(f"\n━━━━━ Biggest FALLERS (v0 → v1; negative delta = dropped) ━━━━━")
    fallers = both.nsmallest(10, "rank_delta")
    for _, r in fallers.iterrows():
        print(f"  {r['name']:<22s}  v0 #{int(r['rank_total_v0']):>4d}  →  v1 #{int(r['rank_total_v1']):>4d}  "
              f"(Δ={int(r['rank_delta']):+d})   "
              f"v0 tot={r['total_impact_v0']:+.2f}  v1 tot={r['total_impact_v1']:+.2f}")


def print_leaderboards(ratings: pd.DataFrame, label: str):
    rotation = ratings.loc[ratings["mp_total"] >= 300].copy()
    print(f"\n━━━━━ [{label}] TOP 15 by total_impact (rotation) ━━━━━")
    print(_pretty(rotation.nlargest(15, "total_impact"),
                  ["name", "o_impact", "d_impact", "total_impact", "mp_total"]))

    print(f"\n━━━━━ [{label}] TOP 10 by o_impact (rotation) ━━━━━")
    print(_pretty(rotation.nlargest(10, "o_impact"),
                  ["name", "o_impact", "d_impact", "total_impact", "mp_total"]))

    print(f"\n━━━━━ [{label}] TOP 10 by d_impact (rotation) ━━━━━")
    print(_pretty(rotation.nlargest(10, "d_impact"),
                  ["name", "o_impact", "d_impact", "total_impact", "mp_total"]))

    print(f"\n━━━━━ [{label}] BOTTOM 10 by total_impact (rotation) ━━━━━")
    print(_pretty(rotation.nsmallest(10, "total_impact"),
                  ["name", "o_impact", "d_impact", "total_impact", "mp_total"]))

    print(f"\n[{label}] distribution:")
    print(f"  mean / median o_impact: {ratings['o_impact'].mean():+.2f} / {ratings['o_impact'].median():+.2f}")
    print(f"  mean / median d_impact: {ratings['d_impact'].mean():+.2f} / {ratings['d_impact'].median():+.2f}")
    print(f"  stddev total_impact:    {ratings['total_impact'].std():.2f}")
    print(f"  range total_impact:     [{ratings['total_impact'].min():+.2f}, {ratings['total_impact'].max():+.2f}]")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", default=DEFAULT_SEASON)
    ap.add_argument("--v0-only", action="store_true", help="skip v1 leverage fit")
    args = ap.parse_args()
    season = args.season

    print(f"\n[smoke-test] HIM v0 vs v1 for {season}\n")
    print("Loading data...")
    player_games = load_player_games(season)
    stints = load_stints(season)
    names = load_player_names(season)
    mp_total = player_games.groupby("player_id")["mp"].sum().rename("mp_total")

    has_leverage = "w_lev" in stints.columns and not args.v0_only
    if args.v0_only:
        print("\n  --v0-only set; skipping v1 leverage fit")
    elif not has_leverage:
        print("\n  stints have no w_lev column — running v0 only")

    # Always do v0
    v0 = fit_and_decorate(stints, player_games, names, mp_total, use_leverage=False, label="v0")
    print_leaderboards(v0, "v0")

    if not has_leverage:
        return

    # v1 with leverage
    v1 = fit_and_decorate(stints, player_games, names, mp_total, use_leverage=True, label="v1")
    print_leaderboards(v1, "v1")

    # Side-by-side comparison
    merged = v0.merge(
        v1[["player_id", "o_impact", "d_impact", "total_impact",
            "rank_total_v1", "rank_off_v1", "rank_def_v1"]],
        on="player_id", how="left", suffixes=("_v0", "_v1"),
    )
    spotlight_watchlist(merged, has_v1=True)
    biggest_rank_changes(merged)

    # Correlation between v0 and v1 ratings (rotation only)
    rot = merged.dropna(subset=["rank_total_v0", "rank_total_v1"])
    r_tot = rot["total_impact_v0"].corr(rot["total_impact_v1"])
    r_off = rot["o_impact_v0"].corr(rot["o_impact_v1"])
    r_def = rot["d_impact_v0"].corr(rot["d_impact_v1"])
    print(f"\n[comparison] v0 vs v1 Pearson correlation (rotation N={len(rot)}):")
    print(f"  total_impact: {r_tot:+.3f}")
    print(f"  o_impact:     {r_off:+.3f}")
    print(f"  d_impact:     {r_def:+.3f}")
    print(f"  (lower correlation = leverage is reshuffling the rankings)")

    print(f"\n[smoke-test] done. No output file written.")


if __name__ == "__main__":
    main()
