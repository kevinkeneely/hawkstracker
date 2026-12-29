"""
Lightweight external-ish validation for HIM v1.

For each rotation player (300+ MP), compute raw on-court net rating per
100 possessions directly from the stints file — no API calls, no scraping.
Correlate with HIM total_impact. Print top disagreements both ways.

Why on-court net rating (and not EPM / DARKO / LEBRON)?
  It's a crude floor test, not a ceiling test. Published RAPM-style
  metrics typically correlate with raw on-court net rating at r = 0.45-0.65,
  because on-court includes the teammate/opponent context that RAPM is
  designed to strip out. If HIM correlates at that level, it's in the
  right family. If it correlates MUCH stronger (r > 0.75), HIM might not
  be doing the lineup separation it should be. If it correlates MUCH
  weaker (r < 0.30), something's wrong.

Usage:
  python3 -m scripts.validate_him_vs_oncourt           # current season
  python3 -m scripts.validate_him_vs_oncourt --season 2025-26
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline.config import SEASON as DEFAULT_SEASON
from pipeline.nba_split_prior_rapm import fit_split_prior_rapm

APP_PUBLIC = Path("app/public")
HOME_COLS = [f"home_{i}" for i in range(1, 6)]
AWAY_COLS = [f"away_{i}" for i in range(1, 6)]


def compute_on_court_per_player(stints: pd.DataFrame, player_ids: list) -> pd.DataFrame:
    """For each player_id, compute their team's net rating per 100 possessions
    across all stints where they were on the floor.

    Determines 'player's team' per game as the side they appeared on in that
    game — handles mid-season trades correctly.
    """
    # Vectorize the on-floor mask lookups
    home_arr = stints[HOME_COLS].to_numpy()
    away_arr = stints[AWAY_COLS].to_numpy()
    game_ids = stints["game_id"].to_numpy()
    home_pts = stints["home_pts"].to_numpy(dtype=float)
    away_pts = stints["away_pts"].to_numpy(dtype=float)
    home_poss = stints["home_poss"].to_numpy(dtype=float)
    away_poss = stints["away_poss"].to_numpy(dtype=float)

    rows = []
    for pid in player_ids:
        on_home = (home_arr == pid).any(axis=1)
        on_away = (away_arr == pid).any(axis=1)
        if not (on_home.any() or on_away.any()):
            continue

        # Player's "side" when on floor: plus signs for their team
        side_home_net  = home_pts[on_home] - away_pts[on_home]
        side_home_poss = home_poss[on_home] + away_poss[on_home]
        side_away_net  = away_pts[on_away] - home_pts[on_away]
        side_away_poss = home_poss[on_away] + away_poss[on_away]

        total_net = float(side_home_net.sum() + side_away_net.sum())
        total_poss = float(side_home_poss.sum() + side_away_poss.sum())
        stints_on = int(on_home.sum() + on_away.sum())

        rows.append({
            "player_id": pid,
            "stints_on": stints_on,
            "poss_on": total_poss,
            "on_court_net_per_100": (100.0 * total_net / total_poss) if total_poss > 0 else np.nan,
        })
    return pd.DataFrame(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", default=DEFAULT_SEASON)
    ap.add_argument("--min-mp", type=int, default=300,
                    help="minimum season minutes to include a player (default 300)")
    args = ap.parse_args()
    season = args.season

    print(f"\n[validate] HIM v1 vs raw on-court net rating for {season}\n")

    # Load
    sp = APP_PUBLIC / f"stints-{season}.json"
    pp = APP_PUBLIC / f"player_games-{season}.json"
    if not sp.exists() or not pp.exists():
        print(f"ERROR: missing {sp} or {pp}")
        sys.exit(1)

    stints = pd.DataFrame(json.loads(sp.read_text())["stints"])
    pg_rows = json.loads(pp.read_text())["rows"]
    player_games = pd.DataFrame(pg_rows)
    names = {r["player_id"]: r.get("player_name") or str(r["player_id"]) for r in pg_rows}

    print(f"  loaded {len(stints):,} stints and {len(player_games):,} player-games")
    if "w_lev" not in stints.columns:
        print("  WARNING: w_lev column missing; running v0 instead of v1")

    # Fit HIM v1
    print(f"\n[validate] fitting HIM v1 (leverage on)...")
    t0 = time.time()
    use_lev = "w_lev" in stints.columns
    ratings = fit_split_prior_rapm(stints, player_games, use_leverage=use_lev)
    print(f"  ✓ fit in {time.time()-t0:.1f}s ({len(ratings):,} players rated)")
    ratings["name"] = ratings["player_id"].map(names)

    # Compute on-court for each rated player
    print(f"\n[validate] computing on-court net rating per player...")
    t0 = time.time()
    on_df = compute_on_court_per_player(stints, ratings["player_id"].tolist())
    print(f"  ✓ computed in {time.time()-t0:.1f}s for {len(on_df):,} players")

    merged = ratings.merge(on_df, on="player_id", how="inner")
    # Attach MP filter
    mp_total = player_games.groupby("player_id")["mp"].sum().rename("mp_total")
    merged = merged.merge(mp_total, on="player_id", how="left")

    rot = merged.loc[merged["mp_total"] >= args.min_mp].copy()
    print(f"\n[validate] rotation filter: {len(rot):,} players with {args.min_mp}+ MP")

    # Correlations
    r_pearson = rot["total_impact"].corr(rot["on_court_net_per_100"])
    r_spearman = rot["total_impact"].corr(rot["on_court_net_per_100"], method="spearman")
    r_off = rot["o_impact"].corr(rot["on_court_net_per_100"])
    r_def = rot["d_impact"].corr(rot["on_court_net_per_100"])

    print(f"\n━━━━━ HIM v1 vs raw on-court net per 100 (N={len(rot)}) ━━━━━")
    print(f"  total_impact → on-court:  Pearson r = {r_pearson:+.3f}   Spearman = {r_spearman:+.3f}")
    print(f"  o_impact     → on-court:  Pearson r = {r_off:+.3f}")
    print(f"  d_impact     → on-court:  Pearson r = {r_def:+.3f}")
    print(f"\n  Expected range for a real RAPM-style metric: 0.45-0.65")
    print(f"  r < 0.30 → something's probably wrong")
    print(f"  r > 0.75 → HIM might be too tied to raw on-court (not doing lineup separation)")

    # Rank disagreement analysis
    rot["him_rank"] = rot["total_impact"].rank(ascending=False, method="min")
    rot["on_rank"]  = rot["on_court_net_per_100"].rank(ascending=False, method="min")
    rot["rank_diff"] = rot["him_rank"] - rot["on_rank"]

    print(f"\n━━━━━ Biggest HIM-OVER-ranks (HIM says star, on-court says role player) ━━━━━")
    print(f"  (negative rank_diff = HIM ranks higher than raw on-court)")
    over = rot.nsmallest(10, "rank_diff")
    for _, r in over.iterrows():
        print(f"  {r['name']:<24s}  HIM #{int(r['him_rank']):>3d} (+{r['total_impact']:.2f})  "
              f"on-court #{int(r['on_rank']):>3d} ({r['on_court_net_per_100']:+.1f}/100)  "
              f"Δ={int(r['rank_diff']):+d}")

    print(f"\n━━━━━ Biggest HIM-UNDER-ranks (on-court loves them, HIM is skeptical) ━━━━━")
    print(f"  (positive rank_diff = HIM ranks lower than raw on-court)")
    under = rot.nlargest(10, "rank_diff")
    for _, r in under.iterrows():
        print(f"  {r['name']:<24s}  HIM #{int(r['him_rank']):>3d} (+{r['total_impact']:.2f})  "
              f"on-court #{int(r['on_rank']):>3d} ({r['on_court_net_per_100']:+.1f}/100)  "
              f"Δ={int(r['rank_diff']):+d}")

    # Sanity: top 10 by each metric
    print(f"\n━━━━━ Top 10 by HIM v1 total_impact ━━━━━")
    top_him = rot.nlargest(10, "total_impact")
    for _, r in top_him.iterrows():
        print(f"  HIM #{int(r['him_rank']):>3d}   {r['name']:<24s}  "
              f"HIM +{r['total_impact']:.2f}   on-court {r['on_court_net_per_100']:+.1f}/100 (#{int(r['on_rank'])})")

    print(f"\n━━━━━ Top 10 by raw on-court net per 100 ━━━━━")
    top_on = rot.nlargest(10, "on_court_net_per_100")
    for _, r in top_on.iterrows():
        print(f"  on-court #{int(r['on_rank']):>3d}  {r['name']:<24s}  "
              f"on-court {r['on_court_net_per_100']:+.1f}/100   HIM +{r['total_impact']:.2f} (#{int(r['him_rank'])})")

    print(f"\n[validate] done.")


if __name__ == "__main__":
    main()
