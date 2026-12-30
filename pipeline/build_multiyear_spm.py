"""
Train a multi-year SPM (Statistical Plus-Minus) prior for HIM v2.

Why this exists: HIM v1's SPM prior is trained on the SAME season it's
predicting (uses 2026-27 player-games to predict 2026-27 impact via Ridge
on 2026-27 stints). That's circular — Giannis gets a weak prior because
the model doesn't "know" his multi-year history.

What this does:
  1. For each training season (default: 2025-26, 2026-27):
     - Fit base RAPM on that season's stints → per-player pure O/D values
     - Build per-player aggregated features from that season's player-games
     - Attach the pure RAPM as the SPM target for those features
  2. Concatenate all per-player-per-season rows into one training set
  3. Weight more recent seasons heavier via exponential recency decay
     (hyperparameter: --season-decay-half-life-days, default 365)
  4. Fit O and D SPM Ridge models on the combined weighted dataset
  5. Save models + per-season per-player features for later use as priors

The saved SPM model learns the general mapping "box-score features → impact"
from multi-season data. At prediction time (in fit_split_prior_rapm_multiyear),
we apply this SPM to each current player's LAST SEASON features — giving us
a Bayesian-pure prior that doesn't leak current-season info.

For truly new-to-NBA players (2026 draftees with no 2025-26 stats), we fall
back to applying the SPM to their current-season features. Acknowledged
compromise — a small cohort.

Usage:
    python3 -m pipeline.build_multiyear_spm
    python3 -m pipeline.build_multiyear_spm \
        --seasons 2025-26 2026-27 \
        --season-decay-half-life-days 365 \
        --spm-alpha 25 \
        --base-rapm-alpha 4000
"""
import argparse
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import sparse
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
import joblib

from pipeline.nba_split_prior_rapm import (
    FEATURE_COLS,
    O_FEATURE_COLS,
    D_FEATURE_COLS,
    build_point_in_time_features,
    build_split_stint_design,
    D_SIGN_FLIP,
    _apply_def_sign_flip,
)

APP_PUBLIC = Path("app/public")


def _load_season(season: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load stints + player_games for a season."""
    sp = APP_PUBLIC / f"stints-{season}.json"
    pp = APP_PUBLIC / f"player_games-{season}.json"
    if not sp.exists() or not pp.exists():
        raise FileNotFoundError(f"{season}: missing {sp} or {pp}")
    stints = pd.DataFrame(json.loads(sp.read_text())["stints"])
    player_games = pd.DataFrame(json.loads(pp.read_text())["rows"])
    return stints, player_games


def fit_base_rapm_for_season(
    stints: pd.DataFrame,
    base_rapm_alpha: float,
) -> tuple[dict[str, float], dict[str, float]]:
    """Run a single base Ridge RAPM fit on one season's stints, return the
    per-player pure O/D coefficients. This is the TARGET for SPM training —
    the thing we want SPM to be able to predict from box-score features."""
    valid = stints.loc[(stints["home_poss"] > 0) & (stints["away_poss"] > 0)].reset_index(drop=True)
    home_cols = [f"home_{i}" for i in range(1, 6)]
    away_cols = [f"away_{i}" for i in range(1, 6)]
    player_ids = sorted(set(valid[home_cols + away_cols].to_numpy().ravel()))
    n_players = len(player_ids)

    X, y_raw, poss_vec, _age_vec, _lev_vec = build_split_stint_design(valid, player_ids)
    lg_ortg = float(np.average(y_raw, weights=poss_vec))
    y_centered = y_raw - lg_ortg

    base_model = Ridge(alpha=base_rapm_alpha, fit_intercept=False, solver="lsqr")
    base_model.fit(X, y_centered, sample_weight=poss_vec)

    pure_off = dict(zip(player_ids, base_model.coef_[:n_players].astype(float)))
    pure_def = dict(zip(player_ids, base_model.coef_[n_players : 2 * n_players].astype(float)))
    return pure_off, pure_def


def season_age_years(season: str, reference_date: pd.Timestamp) -> float:
    """Rough years since the end of a season. 2025-26 season ends ~June 2026.
    Used only for recency weighting in the SPM training, so coarse is fine."""
    end_year = int(season.split("-")[0]) + 1
    season_end = pd.Timestamp(year=end_year, month=6, day=15)
    return max(0.0, (reference_date - season_end).days / 365.25)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", nargs="+", default=["2025-26", "2026-27"],
                    help="seasons to include in SPM training (oldest to newest; "
                         "the LAST one is treated as current for prior-application)")
    ap.add_argument("--season-decay-half-life-days", type=float, default=365.0,
                    help="recency half-life in days for weighting training rows "
                         "across seasons (hyperparameter, tune via CV later)")
    ap.add_argument("--spm-alpha", type=float, default=25.0,
                    help="Ridge regularization for the SPM fit")
    ap.add_argument("--base-rapm-alpha", type=float, default=4000.0,
                    help="Ridge regularization for the per-season base RAPM fits")
    ap.add_argument("--stat-half-life-days", type=float, default=365.0,
                    help="within-season feature half-life (pass to build_point_in_time_features)")
    ap.add_argument("--min-weighted-poss", type=float, default=250.0,
                    help="min weighted possessions to include a player-season row in training")
    # Session 8 (Dec 30 2026) — sign-constrained defensive SPM
    ap.add_argument("--def-positive", action="store_true",
                    help="Fit def_model with Ridge(positive=True) after applying D_SIGN_FLIP so "
                         "every defensive feature contributes in its true direction")
    ap.add_argument("--spm-alpha-def", type=float, default=None,
                    help="Override spm_alpha for def_model only (keeps off_model at --spm-alpha). "
                         "Defaults to --spm-alpha when unset.")
    ap.add_argument("--drop-d-fga", action="store_true",
                    help="Drop d_fga_per_100 from D_FEATURE_COLS before fitting def_model")
    ap.add_argument("--out-suffix", type=str, default="",
                    help="Suffix appended to output joblib paths (e.g. _runA) so experimental "
                         "models don't overwrite production")
    args = ap.parse_args()

    today = pd.Timestamp.today().normalize()
    print(f"[multiyear-spm] training SPM on seasons: {args.seasons}")
    print(f"[multiyear-spm] recency half-life: {args.season_decay_half_life_days} days")
    print(f"[multiyear-spm] reference date: {today.date()}")

    # ── Step 1: fit base RAPM per season, build per-season feature rows ──
    all_training_rows = []
    per_season_features = {}  # season -> features DataFrame (for application later)

    for season in args.seasons:
        print(f"\n[multiyear-spm] processing {season}...")
        t0 = time.time()
        stints, player_games = _load_season(season)
        print(f"  loaded {len(stints):,} stints, {len(player_games):,} player-games")

        # Base RAPM targets for THIS season
        print(f"  fitting base RAPM (alpha={args.base_rapm_alpha})...")
        pure_off, pure_def = fit_base_rapm_for_season(stints, args.base_rapm_alpha)
        print(f"  ✓ got pure RAPM for {len(pure_off):,} players")

        # Per-player aggregated features for THIS season
        feats = build_point_in_time_features(
            player_games,
            cutoff_days=0.0,
            stat_half_life_days=args.stat_half_life_days,
        )
        feats["season"] = season
        feats["target_off"] = feats["player_id"].map(pure_off)
        feats["target_def"] = feats["player_id"].map(pure_def)

        # Season age → recency weight (more recent = closer to 1.0)
        season_age = season_age_years(season, today)
        recency_weight = np.exp(-np.log(2.0) * season_age * 365.25 / args.season_decay_half_life_days)
        feats["season_age_years"] = season_age
        feats["recency_weight"] = recency_weight
        print(f"  season age: {season_age:.2f} years → recency weight {recency_weight:.3f}")
        print(f"  elapsed {time.time()-t0:.1f}s")

        per_season_features[season] = feats.copy()
        all_training_rows.append(feats)

    # ── Step 2: concatenate, filter, and compute final sample weights ──
    combined = pd.concat(all_training_rows, ignore_index=True)
    before = len(combined)
    combined = combined.loc[
        combined["target_off"].notna()
        & combined["target_def"].notna()
        & (combined["weighted_poss"] >= args.min_weighted_poss)
    ].reset_index(drop=True)
    print(f"\n[multiyear-spm] combined training set: {len(combined):,} rows "
          f"(filtered from {before:,} by missing targets / min_weighted_poss)")
    print(f"  per-season row counts:")
    for season, n in combined["season"].value_counts().sort_index().items():
        print(f"    {season}: {n:,}")

    # Final sample weight = weighted_poss × recency_weight
    combined["final_weight"] = combined["weighted_poss"] * combined["recency_weight"]

    # ── Step 3: fit SPM on combined dataset ──
    # Session 8: resolve effective def params
    eff_spm_alpha_def = args.spm_alpha if args.spm_alpha_def is None else args.spm_alpha_def
    eff_d_cols = [c for c in D_FEATURE_COLS if not (args.drop_d_fga and c == "d_fga_per_100")]
    print(f"\n[multiyear-spm] fitting SPM (off alpha={args.spm_alpha}, def alpha={eff_spm_alpha_def}, "
          f"def_positive={args.def_positive}, def_features={len(eff_d_cols)}/{len(D_FEATURE_COLS)}"
          + (" [dropped d_fga_per_100]" if args.drop_d_fga else "") + ")...")
    t0 = time.time()
    off_model = make_pipeline(StandardScaler(), Ridge(alpha=args.spm_alpha, fit_intercept=True))
    def_model = make_pipeline(
        StandardScaler(),
        Ridge(alpha=eff_spm_alpha_def, fit_intercept=True, positive=args.def_positive),
    )

    # HIM v3: split O/D — train each model on its own feature subset
    off_model.fit(
        combined[O_FEATURE_COLS],
        combined["target_off"],
        ridge__sample_weight=combined["final_weight"],
    )
    # Session 8: sign-flip def features before fit when def_positive so positive=True enforces
    # true defensive direction on every column
    def_X_train = _apply_def_sign_flip(combined[eff_d_cols]) if args.def_positive else combined[eff_d_cols]
    def_model.fit(
        def_X_train,
        combined["target_def"],
        ridge__sample_weight=combined["final_weight"],
    )
    print(f"  ✓ SPM fit in {time.time()-t0:.1f}s")

    # Sanity: in-sample predictions, correlations with targets
    off_pred = off_model.predict(combined[O_FEATURE_COLS])
    def_X_pred = _apply_def_sign_flip(combined[eff_d_cols]) if args.def_positive else combined[eff_d_cols]
    def_pred = def_model.predict(def_X_pred)
    r_off = float(np.corrcoef(off_pred, combined["target_off"])[0, 1])
    r_def = float(np.corrcoef(def_pred, combined["target_def"])[0, 1])
    print(f"  in-sample r(pred, target): off={r_off:+.3f}  def={r_def:+.3f}")

    # Top-10 predicted offensive priors for sanity-check (should be stars)
    name_map = {}
    for season in args.seasons:
        _, pg = _load_season(season)
        for r in pg.to_dict("records"):
            if r.get("player_name"):
                name_map[r["player_id"]] = r["player_name"]
    preview = combined.copy()
    preview["off_pred"] = off_pred
    preview["def_pred"] = def_pred
    preview["name"] = preview["player_id"].map(name_map)
    last_season = args.seasons[-2] if len(args.seasons) >= 2 else args.seasons[-1]
    recent_rows = preview.loc[preview["season"] == last_season]
    if len(recent_rows) > 0:
        print(f"\n[multiyear-spm] Top 10 predicted O priors from {last_season} features "
              f"(these will seed current-season Ridge):")
        for _, r in recent_rows.nlargest(10, "off_pred").iterrows():
            print(f"    {r['name'] or r['player_id']:<24s}  "
                  f"pred O={r['off_pred']:+.2f}  pred D={r['def_pred']:+.2f}  "
                  f"(target was O={r['target_off']:+.2f}, D={r['target_def']:+.2f})")

    # ── Step 4: save models + per-season features ──
    suffix = args.out_suffix or ""
    off_path = APP_PUBLIC / f"spm_off_multiyear{suffix}.joblib"
    def_path = APP_PUBLIC / f"spm_def_multiyear{suffix}.joblib"
    joblib.dump(off_model, off_path)
    joblib.dump(def_model, def_path)
    print(f"\n[multiyear-spm] wrote {off_path}")
    print(f"[multiyear-spm] wrote {def_path}")

    # Save per-season features in a single parquet-ish structure.
    # For simplicity just write JSON records keyed by (player_id, season).
    cols_to_save = ["player_id", "season", "weighted_poss"] + FEATURE_COLS
    save_rows = []
    for season, feats in per_season_features.items():
        for r in feats[cols_to_save].to_dict("records"):
            save_rows.append(r)
    feats_out = {
        "seasons": args.seasons,
        "reference_date": str(today.date()),
        "feature_cols": FEATURE_COLS,
        "hyperparams": {
            "season_decay_half_life_days": args.season_decay_half_life_days,
            "spm_alpha": args.spm_alpha,
            "spm_alpha_def": eff_spm_alpha_def,
            "def_positive": args.def_positive,
            "d_feature_cols_used": eff_d_cols,
            "base_rapm_alpha": args.base_rapm_alpha,
            "stat_half_life_days": args.stat_half_life_days,
            "min_weighted_poss": args.min_weighted_poss,
        },
        "rows": save_rows,
    }
    feats_path = APP_PUBLIC / "spm_multiyear_features.json"
    feats_path.write_text(json.dumps(feats_out))
    print(f"[multiyear-spm] wrote {feats_path} ({len(save_rows):,} player-season rows)")
    print(f"\n[multiyear-spm] done. Use fit_split_prior_rapm_multiyear() with these artifacts.")


if __name__ == "__main__":
    main()
