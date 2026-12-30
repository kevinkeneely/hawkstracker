"""
Session 8 helper functions provided by external reviewer (Dec 30 2026).

Three drop-in utilities for the Night 2 holdovers:
  1. inspect_def_spm_coefs — print standardized Ridge weights from saved
     defensive SPM pipeline. Reveals which D_FEATURE_COLS are driving
     Thybulle +2.25 vs Kessler +0.29 and Daniels +0.37 (coefficient
     diagnosis BEFORE engineering any new features).
  2. apply_prior_possession_taper — shrink low-possession SPM priors
     toward 0.0 without flattening starters. Formula:
     prior_adj = prior * (poss / (poss + k_prior)). Reviewer suggests
     k_prior ≈ 400–600. Targets Paul Reed's #4 slot (RAPM delta was
     fully eliminated by alpha decoupling; residual is now almost 100%
     SPM prior from his small-sample D_FEATURE_COLS rates).
  3. fit_hwins_calibration — zero-intercept OLS pts_per_win fit with
     REPLACEMENT_LEVEL anchored to the 10th percentile of rotation
     players. Solves both the 14.23 degenerate refit AND the 13%
     league-total overshoot in one function.

Why the league-wide overshoot (1,390 predicted vs 1,230 actual wins
for 2025-26) happens — reviewer's derivation:
  Possession-weighted mean HIM across all players ≈ 0.0 by construction.
  League-sum hWins collapses to:
    sum_league(hWins) = (0.0 - REPLACEMENT_LEVEL) * (total_league_poss/100) / pts_per_win
  With REPLACEMENT_LEVEL hardcoded at -2.0 and the new tightened HIM
  range [-1.84, +4.47], the constant numerator 2.0 * (total_poss/100)
  grew larger than 1,230 * pts_per_win, pushing predicted league wins
  to 1,390. Fitting pts_per_win through the origin automatically locks
  the league-wide sum onto exactly 1,230 wins.

Quick-start for Session 8:
    from scripts.session8_helpers import inspect_def_spm_coefs
    from pipeline.nba_split_prior_rapm import D_FEATURE_COLS
    print(inspect_def_spm_coefs(feature_cols=D_FEATURE_COLS))
    # Paste the 8-row table to the reviewer for the Session 8 diagnosis.
"""
import joblib
import numpy as np
import pandas as pd


def inspect_def_spm_coefs(
    joblib_path: str = "app/public/spm_def_multiyear.joblib",
    feature_cols: list[str] | None = None,
) -> pd.DataFrame:
    """Print standardized Ridge weights from the saved defensive SPM pipeline."""
    pipe = joblib.load(joblib_path)
    ridge = pipe.named_steps["ridge"] if hasattr(pipe, "named_steps") else pipe
    coefs = np.asarray(ridge.coef_, dtype=float)
    names = feature_cols or [f"f_{i}" for i in range(len(coefs))]
    return (
        pd.DataFrame({"feature": names, "std_coef": coefs, "abs_coef": np.abs(coefs)})
        .sort_values("abs_coef", ascending=False)
        .reset_index(drop=True)
    )


def apply_prior_possession_taper(
    prior,
    poss,
    k_prior: float = 500.0,
) -> np.ndarray:
    """Shrink low-possession SPM priors toward 0.0 without flattening starters.

    Formula: prior_adj = prior * (poss / (poss + k_prior))

    A 630-minute backup (~1400 poss) with prior +1.5 and k_prior=500:
      → prior_adj = 1.5 * (1400/1900) = +1.10 (-27% toward 0)
    A 2000-minute starter (~4400 poss) with prior +2.5:
      → prior_adj = 2.5 * (4400/4900) = +2.25 (-10% only)
    """
    p = np.asarray(prior, dtype=float)
    n = np.maximum(np.asarray(poss, dtype=float), 0.0)
    return p * (n / (n + k_prior))


def fit_hwins_calibration(
    player_df: pd.DataFrame,
    him_col: str = "total_impact",
    poss_col: str = "poss",
    team_col: str = "team",
    actual_team_wins: dict | None = None,
    min_rotation_mp: float = 200.0,
    repl_quantile: float = 0.10,
) -> tuple[float, float, pd.DataFrame]:
    """Anchor REPLACEMENT_LEVEL at a rotation quantile and fit pts_per_win via zero-intercept OLS.

    Returns (replacement_level, pts_per_win, team_totals_df).

    When actual_team_wins is supplied, fits pts_per_win against actual wins
    through the origin. When omitted, enforces exact league-sum conservation
    (1,230 wins across 30 teams × 82 games).
    """
    rot = player_df.loc[player_df["mp"] >= min_rotation_mp, him_col].to_numpy(dtype=float)
    replacement_level = float(np.quantile(rot, repl_quantile))
    replacement_level = min(replacement_level, -0.5)

    pts_above_repl = (
        (player_df[him_col].to_numpy(dtype=float) - replacement_level)
        * (player_df[poss_col].to_numpy(dtype=float) / 100.0)
    )
    work = player_df[[team_col]].copy()
    work["pts_above_repl"] = pts_above_repl
    team_totals = work.groupby(team_col, as_index=False)["pts_above_repl"].sum()

    if actual_team_wins is not None:
        team_totals["actual_wins"] = team_totals[team_col].map(actual_team_wins)
        fit_df = team_totals.dropna(subset=["actual_wins"])
        x = fit_df["pts_above_repl"].to_numpy(dtype=float)
        y = fit_df["actual_wins"].to_numpy(dtype=float)
        slope = float(np.dot(x, y) / np.dot(x, x))
        pts_per_win = 1.0 / slope
    else:
        # Exact league-sum conservation (1,230 wins across 30 teams × 82 games)
        pts_per_win = float(team_totals["pts_above_repl"].sum() / 1230.0)

    team_totals["pred_hwins"] = team_totals["pts_above_repl"] / pts_per_win
    return replacement_level, pts_per_win, team_totals
