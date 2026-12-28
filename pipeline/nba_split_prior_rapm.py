from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import sparse
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

FEATURE_COLS = [
    "tsa_per_100",
    "ts_pct",
    "scoring_value_added",
    "ast_pct",
    "tov_pct",
    "stl_pct",
    "blk_pct",
    "dreb_pct",
    "oreb_pct",
    "three_par",
    "ftr",
    "astd_fg_pct",
    "pf_per_100",
    "deflections_per_100",
    "mpg",
    "age",
    "age_sq",
]


def _shrink_rate(
    num: pd.Series,
    den: pd.Series,
    lg_rate: float,
    prior_strength: float,
) -> pd.Series:
    """Empirical Bayes shrinkage toward a league-average rate."""
    return (num + prior_strength * lg_rate) / (den + prior_strength)


def build_point_in_time_features(
    player_games: pd.DataFrame,
    cutoff_days: float = 0.0,
    stat_half_life_days: float = 365.0,
) -> pd.DataFrame:
    """Aggregate box + tracking rates using only games with age_days >= cutoff_days."""
    hist = player_games.loc[player_games["age_days"] >= cutoff_days].copy()
    if hist.empty:
        raise ValueError(f"No player-game rows found at or before cutoff={cutoff_days}.")

    rel_age = hist["age_days"].to_numpy(dtype=float) - cutoff_days
    hist["w"] = np.exp(-np.log(2.0) * rel_age / stat_half_life_days)
    hist["tsa"] = hist["fga"] + 0.44 * hist["fta"]

    sum_cols = [
        "w", "mp", "poss", "opp_poss", "pts", "fga", "fg3a", "fta", "tsa",
        "ast", "tov", "stl", "blk", "dreb", "oreb", "pf",
        "astd_fgm", "fgm", "deflections",
        "tm_mp", "tm_fgm", "tm_oreb", "opp_dreb", "tm_dreb", "opp_oreb",
        "opp_fga", "opp_fg3a",
    ]
    weighted = hist[sum_cols].mul(hist["w"], axis=0)
    weighted["player_id"] = hist["player_id"].to_numpy()
    weighted["age_w"] = hist["age"].to_numpy(dtype=float) * hist["w"].to_numpy(dtype=float)

    agg = weighted.groupby("player_id", as_index=False).sum()

    lg_ts = float(agg["pts"].sum() / np.maximum(2.0 * agg["tsa"].sum(), 1e-6))
    lg_3par = float(agg["fg3a"].sum() / np.maximum(agg["fga"].sum(), 1e-6))
    lg_ftr = float(agg["fta"].sum() / np.maximum(agg["fga"].sum(), 1e-6))
    lg_astd = float(agg["astd_fgm"].sum() / np.maximum(agg["fgm"].sum(), 1e-6))

    poss_safe = np.maximum(agg["poss"], 1e-6)
    mp_safe = np.maximum(agg["mp"], 1e-6)
    tm_mp_slot = np.maximum(agg["tm_mp"] / 5.0, 1e-6)

    tsa_per_100 = 100.0 * agg["tsa"] / poss_safe
    ts_pct = _shrink_rate(agg["pts"], 2.0 * agg["tsa"], lg_ts, prior_strength=120.0)
    scoring_value_added = tsa_per_100 * (ts_pct - lg_ts)

    ast_denom = np.maximum((mp_safe / tm_mp_slot) * agg["tm_fgm"] - agg["fgm"], 1.0)
    ast_pct = 100.0 * _shrink_rate(agg["ast"], ast_denom, 0.14, prior_strength=150.0)

    plays_used = agg["tsa"] + agg["tov"]
    tov_pct = 100.0 * _shrink_rate(agg["tov"], plays_used, 0.125, prior_strength=80.0)

    stl_denom = mp_safe * np.maximum(agg["opp_poss"], 1.0)
    stl_pct = 100.0 * _shrink_rate(
        agg["stl"] * tm_mp_slot, stl_denom, 0.015, prior_strength=600.0
    )

    blk_denom = mp_safe * np.maximum(agg["opp_fga"] - agg["opp_fg3a"], 1.0)
    blk_pct = 100.0 * _shrink_rate(
        agg["blk"] * tm_mp_slot, blk_denom, 0.018, prior_strength=500.0
    )

    dreb_denom = mp_safe * np.maximum(agg["tm_dreb"] + agg["opp_oreb"], 1.0)
    dreb_pct = 100.0 * _shrink_rate(
        agg["dreb"] * tm_mp_slot, dreb_denom, 0.145, prior_strength=400.0
    )

    oreb_denom = mp_safe * np.maximum(agg["tm_oreb"] + agg["opp_dreb"], 1.0)
    oreb_pct = 100.0 * _shrink_rate(
        agg["oreb"] * tm_mp_slot, oreb_denom, 0.05, prior_strength=400.0
    )

    three_par = _shrink_rate(agg["fg3a"], agg["fga"], lg_3par, prior_strength=60.0)
    ftr = _shrink_rate(agg["fta"], agg["fga"], lg_ftr, prior_strength=60.0)
    astd_fg_pct = _shrink_rate(agg["astd_fgm"], agg["fgm"], lg_astd, prior_strength=40.0)
    pf_per_100 = 100.0 * (agg["pf"] + 3.2) / (poss_safe + 100.0)
    deflections_per_100 = 100.0 * (agg["deflections"] + 2.4) / (poss_safe + 100.0)

    mpg = agg["mp"] / np.maximum(agg["w"], 1e-6)
    age = agg["age_w"] / np.maximum(agg["w"], 1e-6)
    age_centered = age - 26.0

    return pd.DataFrame(
        {
            "player_id": agg["player_id"],
            "weighted_poss": agg["poss"],
            "tsa_per_100": tsa_per_100,
            "ts_pct": ts_pct,
            "scoring_value_added": scoring_value_added,
            "ast_pct": ast_pct,
            "tov_pct": tov_pct,
            "stl_pct": stl_pct,
            "blk_pct": blk_pct,
            "dreb_pct": dreb_pct,
            "oreb_pct": oreb_pct,
            "three_par": three_par,
            "ftr": ftr,
            "astd_fg_pct": astd_fg_pct,
            "pf_per_100": pf_per_100,
            "deflections_per_100": deflections_per_100,
            "mpg": mpg,
            "age": age_centered,
            "age_sq": age_centered ** 2,
        }
    )


def fit_spm_split_priors(
    player_games: pd.DataFrame,
    pure_off_targets: dict[str, float],
    pure_def_targets: dict[str, float],
    cutoff_days: float = 0.0,
    spm_alpha: float = 25.0,
    stat_half_life_days: float = 365.0,
    min_weighted_poss: float = 250.0,
) -> tuple[dict[str, float], dict[str, float], object, object]:
    """Fit separate offensive and defensive SPM Ridge priors strictly before cutoff_days."""
    feats = build_point_in_time_features(
        player_games,
        cutoff_days=cutoff_days,
        stat_half_life_days=stat_half_life_days,
    )
    feats["target_off"] = feats["player_id"].map(pure_off_targets)
    feats["target_def"] = feats["player_id"].map(pure_def_targets)

    train_df = feats.loc[
        feats["target_off"].notna()
        & feats["target_def"].notna()
        & (feats["weighted_poss"] >= min_weighted_poss)
    ]
    if train_df.empty:
        raise ValueError("No players met min_weighted_poss with split RAPM targets.")

    off_model = make_pipeline(StandardScaler(), Ridge(alpha=spm_alpha, fit_intercept=True))
    def_model = make_pipeline(StandardScaler(), Ridge(alpha=spm_alpha, fit_intercept=True))

    off_model.fit(
        train_df[FEATURE_COLS],
        train_df["target_off"],
        ridge__sample_weight=train_df["weighted_poss"],
    )
    def_model.fit(
        train_df[FEATURE_COLS],
        train_df["target_def"],
        ridge__sample_weight=train_df["weighted_poss"],
    )

    weights = np.maximum(feats["weighted_poss"].to_numpy(dtype=float), 1.0)
    off_preds = off_model.predict(feats[FEATURE_COLS])
    def_preds = def_model.predict(feats[FEATURE_COLS])
    off_preds = off_preds - np.average(off_preds, weights=weights)
    def_preds = def_preds - np.average(def_preds, weights=weights)

    off_priors = dict(zip(feats["player_id"], off_preds.astype(float)))
    def_priors = dict(zip(feats["player_id"], def_preds.astype(float)))
    return off_priors, def_priors, off_model, def_model


def build_split_stint_design(
    stints: pd.DataFrame,
    player_ids: list[str],
) -> tuple[sparse.csr_matrix, np.ndarray, np.ndarray, np.ndarray]:
    """Build two-row-per-stint O/D matrix where positive beta means better impact on both ends."""
    home_cols = [f"home_{i}" for i in range(1, 6)]
    away_cols = [f"away_{i}" for i in range(1, 6)]

    p_idx = {pid: i for i, pid in enumerate(player_ids)}
    n_players = len(player_ids)
    n_stints = len(stints)
    n_rows = 2 * n_stints

    home_arr = stints[home_cols].to_numpy()
    away_arr = stints[away_cols].to_numpy()

    rows: list[int] = []
    cols: list[int] = []
    vals: list[float] = []

    for r in range(n_stints):
        r_home_off = 2 * r
        r_away_off = 2 * r + 1

        for pid in home_arr[r]:
            idx = p_idx.get(pid)
            if idx is not None:
                rows.append(r_home_off)
                cols.append(idx)
                vals.append(1.0)
                rows.append(r_away_off)
                cols.append(n_players + idx)
                vals.append(-1.0)

        for pid in away_arr[r]:
            idx = p_idx.get(pid)
            if idx is not None:
                rows.append(r_home_off)
                cols.append(n_players + idx)
                vals.append(-1.0)
                rows.append(r_away_off)
                cols.append(idx)
                vals.append(1.0)

        rows.append(r_home_off)
        cols.append(2 * n_players)
        vals.append(1.0)
        rows.append(r_away_off)
        cols.append(2 * n_players)
        vals.append(-1.0)

    X = sparse.csr_matrix((vals, (rows, cols)), shape=(n_rows, 2 * n_players + 1))

    home_poss = stints["home_poss"].to_numpy(dtype=float)
    away_poss = stints["away_poss"].to_numpy(dtype=float)
    home_pts = stints["home_pts"].to_numpy(dtype=float)
    away_pts = stints["away_pts"].to_numpy(dtype=float)
    age_days = stints["age_days"].to_numpy(dtype=float)

    poss_vec = np.empty(n_rows, dtype=float)
    pts_vec = np.empty(n_rows, dtype=float)
    age_vec = np.empty(n_rows, dtype=float)

    poss_vec[0::2] = home_poss
    poss_vec[1::2] = away_poss
    pts_vec[0::2] = home_pts
    pts_vec[1::2] = away_pts
    age_vec[0::2] = age_days
    age_vec[1::2] = age_days

    y_raw = 100.0 * pts_vec / np.maximum(poss_vec, 1e-6)
    return X, y_raw, poss_vec, age_vec


def _make_beta_prior(
    player_ids: list[str],
    off_priors: dict[str, float],
    def_priors: dict[str, float],
    hca_prior: float = 1.25,
) -> np.ndarray:
    off_vec = [off_priors.get(pid, 0.0) for pid in player_ids]
    def_vec = [def_priors.get(pid, 0.0) for pid in player_ids]
    return np.array(off_vec + def_vec + [hca_prior], dtype=float)


def tune_split_prior_rapm(
    stints: pd.DataFrame,
    player_games: pd.DataFrame,
    alphas: list[float],
    half_lives: list[float],
    cutoffs_days: list[float],
    val_window_days: float = 90.0,
    spm_alpha: float = 25.0,
    base_rapm_alpha: float = 4000.0,
    hca_prior: float = 1.25,
) -> tuple[dict[str, float], pd.DataFrame]:
    """Tune (alpha, half_life_days) on O/D split RAPM with leak-free fold SPM priors."""
    valid = stints.loc[(stints["home_poss"] > 0) & (stints["away_poss"] > 0)].reset_index(drop=True)
    home_cols = [f"home_{i}" for i in range(1, 6)]
    away_cols = [f"away_{i}" for i in range(1, 6)]
    player_ids = sorted(set(valid[home_cols + away_cols].to_numpy().ravel()))
    n_players = len(player_ids)

    X, y_raw, poss_vec, age_vec = build_split_stint_design(valid, player_ids)

    fold_data = []
    for cutoff in cutoffs_days:
        train_idx = np.flatnonzero(age_vec >= cutoff)
        val_idx = np.flatnonzero((age_vec < cutoff) & (age_vec >= cutoff - val_window_days))
        if len(train_idx) == 0 or len(val_idx) == 0:
            continue

        lg_ortg = float(np.average(y_raw[train_idx], weights=poss_vec[train_idx]))
        y_centered = y_raw - lg_ortg

        base_model = Ridge(alpha=base_rapm_alpha, fit_intercept=False, solver="lsqr")
        base_model.fit(X[train_idx], y_centered[train_idx], sample_weight=poss_vec[train_idx])
        pure_off = dict(zip(player_ids, base_model.coef_[:n_players]))
        pure_def = dict(zip(player_ids, base_model.coef_[n_players : 2 * n_players]))

        off_priors, def_priors, _, _ = fit_spm_split_priors(
            player_games, pure_off, pure_def, cutoff_days=cutoff, spm_alpha=spm_alpha,
        )
        beta_prior_fold = _make_beta_prior(player_ids, off_priors, def_priors, hca_prior=hca_prior)
        y_res_fold = y_centered - (X @ beta_prior_fold)
        fold_data.append((cutoff, train_idx, val_idx, y_res_fold))

    if not fold_data:
        raise ValueError("No valid time-split folds found; adjust cutoffs_days or val_window_days.")

    cv_rows = []
    for half_life in half_lives:
        for alpha in alphas:
            weighted_sq_err = 0.0
            total_val_poss = 0.0
            for cutoff, train_idx, val_idx, y_res_fold in fold_data:
                rel_age = age_vec[train_idx] - cutoff
                decay = np.exp(-np.log(2.0) * rel_age / half_life)
                train_w = poss_vec[train_idx] * decay
                model = Ridge(alpha=alpha, fit_intercept=False, solver="lsqr")
                model.fit(X[train_idx], y_res_fold[train_idx], sample_weight=train_w)
                err = y_res_fold[val_idx] - (X[val_idx] @ model.coef_)
                weighted_sq_err += float(np.sum(poss_vec[val_idx] * (err ** 2)))
                total_val_poss += float(np.sum(poss_vec[val_idx]))
            cv_rows.append({
                "alpha": float(alpha),
                "half_life_days": float(half_life),
                "cv_weighted_rmse": float(np.sqrt(weighted_sq_err / total_val_poss)),
                "val_poss": total_val_poss,
            })

    cv_table = (
        pd.DataFrame(cv_rows).sort_values("cv_weighted_rmse", ascending=True).reset_index(drop=True)
    )
    best_params = {
        "alpha": float(cv_table.loc[0, "alpha"]),
        "half_life_days": float(cv_table.loc[0, "half_life_days"]),
    }
    return best_params, cv_table


def fit_split_prior_rapm(
    stints: pd.DataFrame,
    player_games: pd.DataFrame,
    alpha: float = 2500.0,
    half_life_days: float = 540.0,
    spm_alpha: float = 25.0,
    base_rapm_alpha: float = 4000.0,
    hca_prior: float = 1.25,
) -> pd.DataFrame:
    """Fit full O-Impact, D-Impact, and Total Impact per 100 possessions."""
    valid = stints.loc[(stints["home_poss"] > 0) & (stints["away_poss"] > 0)].reset_index(drop=True)
    home_cols = [f"home_{i}" for i in range(1, 6)]
    away_cols = [f"away_{i}" for i in range(1, 6)]
    player_ids = sorted(set(valid[home_cols + away_cols].to_numpy().ravel()))
    n_players = len(player_ids)

    X, y_raw, poss_vec, age_vec = build_split_stint_design(valid, player_ids)
    lg_ortg = float(np.average(y_raw, weights=poss_vec))
    y_centered = y_raw - lg_ortg

    base_model = Ridge(alpha=base_rapm_alpha, fit_intercept=False, solver="lsqr")
    base_model.fit(X, y_centered, sample_weight=poss_vec)
    pure_off = dict(zip(player_ids, base_model.coef_[:n_players]))
    pure_def = dict(zip(player_ids, base_model.coef_[n_players : 2 * n_players]))

    off_priors, def_priors, _, _ = fit_spm_split_priors(
        player_games, pure_off, pure_def, cutoff_days=0.0, spm_alpha=spm_alpha,
    )
    beta_prior = _make_beta_prior(player_ids, off_priors, def_priors, hca_prior=hca_prior)
    y_residual = y_centered - (X @ beta_prior)

    decay = np.exp(-np.log(2.0) * age_vec / half_life_days)
    sample_weight = poss_vec * decay

    model = Ridge(alpha=alpha, fit_intercept=False, solver="lsqr")
    model.fit(X, y_residual, sample_weight=sample_weight)
    beta_hat = beta_prior + model.coef_

    o_prior = beta_prior[:n_players]
    d_prior = beta_prior[n_players : 2 * n_players]
    o_impact = beta_hat[:n_players]
    d_impact = beta_hat[n_players : 2 * n_players]

    return (
        pd.DataFrame({
            "player_id": player_ids,
            "o_prior": o_prior,
            "d_prior": d_prior,
            "o_impact": o_impact,
            "d_impact": d_impact,
            "total_impact": o_impact + d_impact,
        })
        .sort_values("total_impact", ascending=False)
        .reset_index(drop=True)
    )
