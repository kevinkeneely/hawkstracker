"""
Session 3 Step 1 — smoke-test the existing SPM/RAPM code on our actual data.

Loads player_games-<season>.json and stints-<season>.json, runs them
through pipeline.nba_split_prior_rapm's fit_split_prior_rapm(), and
prints the top 15 players by total_impact as a sanity check.

This is HIM v0 — no leverage weighting, no luck adjustment, no cross-season
prior. Just "does the existing split-RAPM code consume our data cleanly
and produce believable numbers?"

Usage:
    python3 -m scripts.smoke_test_him              # current season
    python3 -m scripts.smoke_test_him --season 2025-26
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
    return df


def load_player_names(season: str) -> dict:
    """player_id -> display name, for pretty-printing the leaderboard."""
    pg_path = APP_PUBLIC / f"player_games-{season}.json"
    d = json.loads(pg_path.read_text())
    return {r["player_id"]: r.get("player_name") or str(r["player_id"])
            for r in d["rows"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", default=DEFAULT_SEASON)
    args = ap.parse_args()
    season = args.season

    print(f"\n[smoke-test] HIM v0 for {season}\n")

    print("Loading data...")
    player_games = load_player_games(season)
    stints = load_stints(season)
    names = load_player_names(season)

    # Quick schema check — print the columns so we can see them in the log
    print(f"\n  player_games columns ({len(player_games.columns)}): {list(player_games.columns)}")
    print(f"  stints columns ({len(stints.columns)}): {list(stints.columns)}")

    print(f"\nFitting split prior-informed RAPM (this may take ~30-60s)...")
    t0 = time.time()
    try:
        ratings = fit_split_prior_rapm(
            stints,
            player_games,
            # Defaults from nba_split_prior_rapm.py — tune in Session 3 Step 2+
            alpha=2500.0,
            half_life_days=540.0,
            spm_alpha=25.0,
            base_rapm_alpha=4000.0,
            hca_prior=1.25,
        )
    except Exception as e:
        print(f"\n❌ FIT FAILED: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
    elapsed = time.time() - t0
    print(f"  ✓ fit completed in {elapsed:.1f}s")

    # Attach display names
    ratings["name"] = ratings["player_id"].map(names)

    # Filter to rotation players so the leaderboard isn't dominated by
    # 10-possession cameos with huge variance. The player_games rows carry
    # minutes; sum them to get season MP per player.
    mp_total = player_games.groupby("player_id")["mp"].sum().rename("mp_total")
    ratings = ratings.merge(mp_total, on="player_id", how="left")
    rotation = ratings.loc[ratings["mp_total"] >= 300].copy()

    print(f"\n[smoke-test] {len(ratings):,} players rated, "
          f"{len(rotation):,} with 300+ minutes (rotation filter)")

    def _pretty(df, cols):
        return df[cols].to_string(index=False, float_format=lambda x: f"{x:+.2f}")

    print(f"\n━━━━━ TOP 15 by total_impact (rotation players only) ━━━━━")
    print(_pretty(rotation.nlargest(15, "total_impact"),
                  ["name", "o_impact", "d_impact", "total_impact", "mp_total"]))

    print(f"\n━━━━━ TOP 10 by o_impact (rotation) ━━━━━")
    print(_pretty(rotation.nlargest(10, "o_impact"),
                  ["name", "o_impact", "d_impact", "total_impact", "mp_total"]))

    print(f"\n━━━━━ TOP 10 by d_impact (rotation) ━━━━━")
    print(_pretty(rotation.nlargest(10, "d_impact"),
                  ["name", "o_impact", "d_impact", "total_impact", "mp_total"]))

    print(f"\n━━━━━ BOTTOM 10 by total_impact (rotation) ━━━━━")
    print(_pretty(rotation.nsmallest(10, "total_impact"),
                  ["name", "o_impact", "d_impact", "total_impact", "mp_total"]))

    # Basic sanity numbers
    print(f"\n[smoke-test] distribution:")
    print(f"  mean / median o_impact: {ratings['o_impact'].mean():+.2f} / {ratings['o_impact'].median():+.2f}")
    print(f"  mean / median d_impact: {ratings['d_impact'].mean():+.2f} / {ratings['d_impact'].median():+.2f}")
    print(f"  stddev total_impact:    {ratings['total_impact'].std():.2f}")
    print(f"  range total_impact:     [{ratings['total_impact'].min():+.2f}, {ratings['total_impact'].max():+.2f}]")

    print(f"\n[smoke-test] done. No output file written — this is a read-only test.")


if __name__ == "__main__":
    main()
