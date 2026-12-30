"""Session 8 diagnostic: A/B test sign-constrained defensive SPM.

Runs:
  A) Full D_FEATURE_COLS with sign flip + positive=True, spm_alpha_def=200
  B) D_FEATURE_COLS minus d_fga_per_100, same config

For each run, prints the 8 (or 7) standardized Ridge coefficients and d_prior
for Dyson Daniels, Walker Kessler, Matisse Thybulle, Paul Reed computed from
their current-season (2026-27) features.

Does NOT overwrite the production spm_def_multiyear.joblib — diagnostic only.
"""
import json
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from pipeline.build_multiyear_spm import (
    _load_season,
    fit_base_rapm_for_season,
    season_age_years,
)
from pipeline.nba_split_prior_rapm import (
    D_FEATURE_COLS,
    D_SIGN_FLIP,
    _apply_def_sign_flip,
    build_point_in_time_features,
)

SEASONS = ["2023-24", "2024-25", "2025-26", "2026-27"]
SPM_ALPHA_DEF = 200.0
SEASON_DECAY_HL = 365.0
BASE_RAPM_ALPHA = 4000.0
STAT_HL = 365.0
MIN_WP = 250.0

TARGETS = ["Dyson Daniels", "Walker Kessler", "Matisse Thybulle", "Paul Reed"]


def build_training_set():
    today = pd.Timestamp.today().normalize()
    all_rows = []
    per_season_features = {}
    for season in SEASONS:
        print(f"[build] {season}...")
        t0 = time.time()
        stints, player_games = _load_season(season)
        pure_off, pure_def = fit_base_rapm_for_season(stints, BASE_RAPM_ALPHA)
        feats = build_point_in_time_features(player_games, cutoff_days=0.0, stat_half_life_days=STAT_HL)
        feats["season"] = season
        feats["target_off"] = feats["player_id"].map(pure_off)
        feats["target_def"] = feats["player_id"].map(pure_def)
        season_age = season_age_years(season, today)
        feats["recency_weight"] = np.exp(-np.log(2.0) * season_age * 365.25 / SEASON_DECAY_HL)
        per_season_features[season] = feats.copy()
        all_rows.append(feats)
        print(f"  elapsed {time.time()-t0:.1f}s, recency_weight={feats['recency_weight'].iloc[0]:.3f}")
    combined = pd.concat(all_rows, ignore_index=True)
    combined = combined.loc[
        combined["target_off"].notna()
        & combined["target_def"].notna()
        & (combined["weighted_poss"] >= MIN_WP)
    ].reset_index(drop=True)
    combined["final_weight"] = combined["weighted_poss"] * combined["recency_weight"]
    print(f"[build] training set: {len(combined):,} rows")
    return combined, per_season_features


def fit_def_model(combined, d_cols, spm_alpha_def=SPM_ALPHA_DEF, positive=True):
    """Fit def_model with sign-flipped features + positive=True Ridge."""
    X_raw = combined[d_cols]
    X_fit = _apply_def_sign_flip(X_raw) if positive else X_raw
    model = make_pipeline(
        StandardScaler(),
        Ridge(alpha=spm_alpha_def, fit_intercept=True, positive=positive),
    )
    model.fit(X_fit, combined["target_def"].to_numpy(dtype=float),
              ridge__sample_weight=combined["final_weight"].to_numpy(dtype=float))
    return model


def print_coefs(model, d_cols, label):
    ridge = model.named_steps["ridge"]
    coefs = ridge.coef_
    print(f"\n=== Run {label}: {len(d_cols)} features, spm_alpha_def={SPM_ALPHA_DEF}, positive=True ===")
    df = pd.DataFrame({
        "feature": d_cols,
        "std_coef": coefs,
        "abs_coef": np.abs(coefs),
        "sign_flipped": [col in D_SIGN_FLIP for col in d_cols],
    }).sort_values("abs_coef", ascending=False).reset_index(drop=True)
    tot = df["abs_coef"].sum()
    df["pct_weight"] = (df["abs_coef"] / tot * 100).round(1)
    print(df.to_string(index=False))


def print_d_priors(model, d_cols, per_season_features, label):
    """Compute d_prior for TARGETS from their 2026-27 features."""
    feats_2627 = per_season_features["2026-27"]
    # Map player name → player_id
    pg_2627 = pd.DataFrame(json.loads(Path("app/public/player_games-2026-27.json").read_text())["rows"])
    name_to_pid = {}
    for name in TARGETS:
        pids = pg_2627.loc[pg_2627["player_name"] == name, "player_id"].unique()
        if len(pids) > 0:
            name_to_pid[name] = pids[0]
    rows = feats_2627.loc[feats_2627["player_id"].isin(name_to_pid.values())]
    X = rows[d_cols]
    X_pred = _apply_def_sign_flip(X)
    preds = model.predict(X_pred)
    # Demean using full 2026-27 cohort for comparability
    all_X = feats_2627[d_cols]
    all_X_pred = _apply_def_sign_flip(all_X)
    all_preds = model.predict(all_X_pred)
    weights = np.maximum(feats_2627["weighted_poss"].to_numpy(dtype=float), 1.0)
    mean_adj = float(np.average(all_preds, weights=weights))
    preds = preds - mean_adj
    print(f"\n[Run {label}] d_prior (demeaned):")
    out = pd.DataFrame({"player": rows["player_id"].map({v: k for k, v in name_to_pid.items()}), "d_prior": preds})
    print(out.to_string(index=False))


def main():
    combined, per_season_features = build_training_set()
    # Run A: full 8 features
    model_a = fit_def_model(combined, list(D_FEATURE_COLS))
    print_coefs(model_a, list(D_FEATURE_COLS), "A (full)")
    print_d_priors(model_a, list(D_FEATURE_COLS), per_season_features, "A")
    # Run B: drop d_fga_per_100
    d_cols_b = [c for c in D_FEATURE_COLS if c != "d_fga_per_100"]
    model_b = fit_def_model(combined, d_cols_b)
    print_coefs(model_b, d_cols_b, "B (no d_fga)")
    print_d_priors(model_b, d_cols_b, per_season_features, "B")


if __name__ == "__main__":
    main()
