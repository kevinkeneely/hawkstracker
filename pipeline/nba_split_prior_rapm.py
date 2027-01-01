from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import sparse
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

# HIM v3 (Dec 29 2026): split O/D feature columns, zone shooting, defensive tracking.
# Age removed per design principle (HIM is descriptive, not predictive — a 36-yo
# who actually played at All-NBA level this season shouldn't get nudged down).
O_FEATURE_COLS = [
    "tsa_per_100", "scoring_value_added",
    "ast_pct", "tov_pct", "oreb_pct",
    "three_par", "ftr", "astd_fg_pct",
    "mpg",
]  # 9 features — Session 14 pruned 6 zero-weight features per
   # Session 13 SPM coef diagnostic: ts_pct (−0.0010, subsumed by
   # scoring_value_added), at_rim_rate / corner_3_rate / midrange_rate
   # (0.0000 — multicollinear: rates sum to 1.0 with three_par),
   # at_rim_pct / corner_3_pct (0.0000 — subsumed by ts_pct components).

D_FEATURE_COLS = [
    "stl_pct", "blk_pct", "dreb_pct",
    "pf_per_100", "deflections_per_100",
    "disruption_per_100",  # Session 12 (Dec 31 2026): (stl + charges + 0.35*defl) / opp_poss
    "d_fga_per_100", "pct_plusminus",
    "mpg",
]  # 9 features

# Session 8: sign-constrained defensive Ridge (reviewer prescription Dec 30 2026).
# Flip "lower = better defense" features so every D-feature contributes
# in the +direction after Ridge(positive=True) constrains coefficients >= 0.
# This prevents pct_plusminus (39% weight pre-fix) from hoarding the L2 budget
# and nulling out blk_pct (-0.0054) via collinearity + noise.
D_SIGN_FLIP = {
    "pct_plusminus": -1.0,   # opponents shooting below expected = positive D
    "pf_per_100": -1.0,      # fewer fouls = positive D
    "d_fga_per_100": -1.0,   # targeted less often = positive D (A/B drop candidate)
}

def _apply_def_sign_flip(X):
    """Apply D_SIGN_FLIP to a DataFrame's defensive feature columns in place of a copy."""
    X_out = X.copy()
    for col, sign in D_SIGN_FLIP.items():
        if col in X_out.columns:
            X_out[col] = X_out[col] * sign
    return X_out


# Session 13 (Dec 31 2026): possession-based shrinkage for d_prior.
# Targets the Paul Reed / backup-big false-positive problem (#6 in Session
# 12 top-10). Reviewer prescription: prior_adj = prior * poss / (poss + k_prior)
# with k ≈ 400-600. Applied only to d_prior; o_prior is left alone.
K_PRIOR_DEF = 300.0


def _apply_kprior_taper_def(def_preds, player_ids, current_feats_df, k_prior=K_PRIOR_DEF):
    """Shrink d_prior toward 0 for players with few current-season possessions.

    Uses CURRENT-season weighted_poss (not prior season), so:
      - Starters (poss >> k_prior): taper ≈ 1, prior stays strong
      - Backup bigs (poss ≈ k_prior): taper ≈ 0.5, prior halved
      - Returning players not yet playing (poss = 0): taper = 0, prior zeroed

    Caller MUST re-demean after this (so tapering doesn't shift the league
    average and bump REPLACEMENT_LEVEL at calibration time).
    """
    current_poss_by_pid = dict(zip(
        current_feats_df["player_id"].astype(int),
        current_feats_df["weighted_poss"].astype(float),
    ))
    player_poss = np.array(
        [current_poss_by_pid.get(int(pid), 0.0) for pid in player_ids],
        dtype=float,
    )
    taper = player_poss / (player_poss + k_prior)
    return def_preds * taper

# Union for backward-compat (downstream code that iterates "all features").
# Preserves order: O first, then D-only additions.
_D_ONLY = [c for c in D_FEATURE_COLS if c not in O_FEATURE_COLS]
FEATURE_COLS = O_FEATURE_COLS + _D_ONLY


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
        "astd_fgm", "fgm", "deflections", "charges_drawn",
        "tm_mp", "tm_fgm", "tm_oreb", "opp_dreb", "tm_dreb", "opp_oreb",
        "opp_fga", "opp_fg3a",
        # HIM v3: zone shooting + defensive tracking columns
        "rim_fga", "rim_fgm", "corner3_fga", "corner3_fgm", "midrange_fga",
        "d_fga", "d_fgm", "d_exp_fgm",
    ]
    # Fill any missing new columns with 0 for defensive safety
    # (old player_games files without zone/tracking/charges joined in)
    for _c in ["rim_fga", "rim_fgm", "corner3_fga", "corner3_fgm", "midrange_fga",
               "d_fga", "d_fgm", "d_exp_fgm", "charges_drawn"]:
        if _c not in hist.columns:
            hist[_c] = 0.0
        else:
            hist[_c] = hist[_c].fillna(0.0)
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

    # Session 9 (Dec 30 2026) fix: Lester Quinones bug.
    # Old formula `100 * tsa / poss_safe` with poss_safe=max(poss, 1e-6)
    # exploded to tsa_per_100 = 2.1e9 for a player with ~0 recorded possessions
    # but non-zero shot attempts. That outlier poisoned np.mean(off_preds) in
    # downstream SPM inference, which demeaned every other player to ~-91,236.
    # Fix: empirical-Bayes smoothing toward league avg (~21 TSA / 100 poss),
    # k=100 pseudo-possessions. Matches the pattern used by pf_per_100 and
    # deflections_per_100 on neighboring lines.
    tsa_per_100 = 100.0 * (agg["tsa"] + 21.0) / (np.maximum(agg["poss"], 0.0) + 100.0)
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
    # Session 12 (Dec 31 2026): disruption_per_100 per reviewer prescription.
    # Compound ball-hawk feature: (stl + charges + 0.35*deflections) per 100
    # OPPONENT possessions (defensive events happen on opp poss). EB smoothing
    # matches deflections_per_100/pf_per_100 pattern — adds 100 pseudo-poss
    # with ~2.4 prior events (~2.4/100 = league-average disruption rate: stl
    # ~1.5 + 0.35*defl ~0.84 + charges ~0.08 = ~2.4). Prior prevents the same
    # class of outlier-poisoning bug fixed on tsa_per_100 in Session 9.
    disruption_per_100 = 100.0 * (
        agg["stl"] + agg["charges_drawn"] + 0.35 * agg["deflections"] + 2.4
    ) / (np.maximum(agg["opp_poss"], 0.0) + 100.0)

    # Session 9 (Dec 30 2026) fix: mpg was 4-8x inflated for older seasons.
    # Root cause: `sum_cols` includes "w", so `weighted["w"] = w * w = w²` after
    # the .mul(hist["w"]) step. Dividing weighted-mp (sum of mp*w) by agg["w"]
    # (sum of w²) gave inflated values whenever w<1 (older games). Example: Luka
    # 2023-24 mpg = 286 (should be ~36). Fix: compute mpg from raw unweighted
    # per-game minutes over game count, then clip to [0, 48].
    _n_games = player_games.loc[player_games["age_days"] >= cutoff_days].groupby("player_id").size()
    _raw_mp = player_games.loc[player_games["age_days"] >= cutoff_days].groupby("player_id")["mp"].sum()
    _mpg_series = (_raw_mp / _n_games.replace(0, 1)).reindex(agg["player_id"]).fillna(0.0)
    mpg = np.clip(_mpg_series.to_numpy(dtype=float), 0.0, 48.0)
    age = agg["age_w"] / np.maximum(agg["w"], 1e-6)
    age_centered = age - 26.0

    # HIM v3: zone shooting derived features
    # Rates are relative to total FGA. Shrinkage priors tuned to league avgs.
    lg_rim_rate = float(agg["rim_fga"].sum() / np.maximum(agg["fga"].sum(), 1e-6))
    lg_corner3_rate = float(agg["corner3_fga"].sum() / np.maximum(agg["fga"].sum(), 1e-6))
    lg_mid_rate = float(agg["midrange_fga"].sum() / np.maximum(agg["fga"].sum(), 1e-6))
    at_rim_rate = _shrink_rate(agg["rim_fga"], agg["fga"], lg_rim_rate, prior_strength=60.0)
    corner_3_rate = _shrink_rate(agg["corner3_fga"], agg["fga"], lg_corner3_rate, prior_strength=60.0)
    midrange_rate = _shrink_rate(agg["midrange_fga"], agg["fga"], lg_mid_rate, prior_strength=60.0)

    # Zone FG% — corner3 needs heavier shrinkage (small sample per player).
    lg_rim_pct = float(agg["rim_fgm"].sum() / np.maximum(agg["rim_fga"].sum(), 1e-6))
    lg_corner3_pct = float(agg["corner3_fgm"].sum() / np.maximum(agg["corner3_fga"].sum(), 1e-6))
    at_rim_pct = _shrink_rate(agg["rim_fgm"], agg["rim_fga"], lg_rim_pct, prior_strength=200.0)
    corner_3_pct = _shrink_rate(agg["corner3_fgm"], agg["corner3_fga"], lg_corner3_pct, prior_strength=600.0)

    # HIM v3: defensive tracking derived features
    # d_fga is per-game constant per player; weighted-summed with poss, their
    # ratio gives per-100-poss. pct_plusminus derived from d_fgm and d_exp_fgm
    # (both already added to player_games via add_defense_tracking_to_player_games).
    d_fga_per_100 = 100.0 * agg["d_fga"] / poss_safe
    # pct_plusminus shrunk toward 0 by sample size (total d_fga). A player with
    # ~400 total weighted d_fga (~70 games x 6 per game) gets 50% shrinkage;
    # low-MP defensive specialists get pulled much harder toward league avg.
    # Dec 29 2026 Night 1 fix: Session 6 v3's initial version used unshrunk
    # pct_plusminus, which over-rewarded small-sample specialists (Essengue,
    # Thybulle, Edey) in the top-10. This shrinkage restores sanity.
    pct_plusminus = _shrink_rate(
        agg["d_fgm"] - agg["d_exp_fgm"],
        agg["d_fga"],
        0.0,
        prior_strength=400.0,
    )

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
            "disruption_per_100": disruption_per_100,  # Session 12
            "mpg": mpg,
            "age": age_centered,
            "age_sq": age_centered ** 2,
            # HIM v3 additions
            "at_rim_rate": at_rim_rate,
            "corner_3_rate": corner_3_rate,
            "midrange_rate": midrange_rate,
            "at_rim_pct": at_rim_pct,
            "corner_3_pct": corner_3_pct,
            "d_fga_per_100": d_fga_per_100,
            "pct_plusminus": pct_plusminus,
        }
    )


def fit_spm_split_priors(
    player_games: pd.DataFrame,
    pure_off_targets: dict[str, float],
    pure_def_targets: dict[str, float],
    cutoff_days: float = 0.0,
    spm_alpha: float = 25.0,
    spm_alpha_def: float | None = None,
    stat_half_life_days: float = 365.0,
    min_weighted_poss: float = 250.0,
    d_feature_cols: list[str] | None = None,
    def_positive: bool = False,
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

    # Session 8: resolve effective params.
    eff_alpha_def = spm_alpha if spm_alpha_def is None else spm_alpha_def
    eff_d_cols = list(D_FEATURE_COLS) if d_feature_cols is None else list(d_feature_cols)

    off_model = make_pipeline(StandardScaler(), Ridge(alpha=spm_alpha, fit_intercept=True))
    def_model = make_pipeline(
        StandardScaler(),
        Ridge(alpha=eff_alpha_def, fit_intercept=True, positive=def_positive),
    )

    # HIM v3: split O/D — each model trains on its own feature subset.
    off_model.fit(
        train_df[O_FEATURE_COLS],
        train_df["target_off"],
        ridge__sample_weight=train_df["weighted_poss"],
    )
    # Session 8: sign-flip def features before fit so positive=True enforces
    # true defensive direction on every column.
    def_X_train = _apply_def_sign_flip(train_df[eff_d_cols]) if def_positive else train_df[eff_d_cols]
    def_model.fit(
        def_X_train,
        train_df["target_def"],
        ridge__sample_weight=train_df["weighted_poss"],
    )

    weights = np.maximum(feats["weighted_poss"].to_numpy(dtype=float), 1.0)
    off_preds = off_model.predict(feats[O_FEATURE_COLS])
    def_X_pred = _apply_def_sign_flip(feats[eff_d_cols]) if def_positive else feats[eff_d_cols]
    def_preds = def_model.predict(def_X_pred)
    off_preds = off_preds - np.average(off_preds, weights=weights)
    def_preds = def_preds - np.average(def_preds, weights=weights)

    off_priors = dict(zip(feats["player_id"], off_preds.astype(float)))
    def_priors = dict(zip(feats["player_id"], def_preds.astype(float)))
    return off_priors, def_priors, off_model, def_model


def build_split_stint_design(
    stints: pd.DataFrame,
    player_ids: list[str],
) -> tuple[sparse.csr_matrix, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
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

    # Per-stint leverage weight (w_lev in [0, 1]). Absent → all 1.0.
    # Both rows of the 2-row-per-stint expansion share the stint's weight.
    if "w_lev" in stints.columns:
        lev_src = stints["w_lev"].to_numpy(dtype=float)
    else:
        lev_src = np.ones(len(stints), dtype=float)
    lev_vec = np.empty(n_rows, dtype=float)
    lev_vec[0::2] = lev_src
    lev_vec[1::2] = lev_src
    return X, y_raw, poss_vec, age_vec, lev_vec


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
    use_leverage: bool = False,
) -> tuple[dict[str, float], pd.DataFrame]:
    """Tune (alpha, half_life_days) on O/D split RAPM with leak-free fold SPM priors.

    When use_leverage=True, the final residual Ridge fit multiplies poss_vec * decay
    by the per-stint w_lev column (from pipeline.add_leverage). The base RAPM fit
    and SPM priors are NOT leverage-weighted — those represent overall player
    impact; leverage is a belief about which possessions the DEVIATION from prior
    should be learned from.
    """
    valid = stints.loc[(stints["home_poss"] > 0) & (stints["away_poss"] > 0)].reset_index(drop=True)
    home_cols = [f"home_{i}" for i in range(1, 6)]
    away_cols = [f"away_{i}" for i in range(1, 6)]
    player_ids = sorted(set(valid[home_cols + away_cols].to_numpy().ravel()))
    n_players = len(player_ids)

    X, y_raw, poss_vec, age_vec, lev_vec = build_split_stint_design(valid, player_ids)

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
                if use_leverage:
                    train_w = train_w * lev_vec[train_idx]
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
    alpha_off: float | None = None,  # HIM v3 Night 2: if set, overrides alpha for offensive Ridge
    alpha_def: float | None = None,  # HIM v3 Night 2: if set, overrides alpha for defensive Ridge
    half_life_days: float = 30.0,  # HIM v3 Night 1: CV-tuned via sweep_half_life.py (Pearson_tot peaks at 30d)
    spm_alpha: float = 25.0,
    base_rapm_alpha: float = 4000.0,
    hca_prior: float = 1.25,
    use_leverage: bool = False,
) -> pd.DataFrame:
    """Fit full O-Impact, D-Impact, and Total Impact per 100 possessions.

    When use_leverage=True, multiplies the final residual Ridge sample_weight
    by the per-stint w_lev column (read from the stints frame via
    build_split_stint_design). Base RAPM and SPM priors are unaffected —
    they stay all-possession averages.
    """
    valid = stints.loc[(stints["home_poss"] > 0) & (stints["away_poss"] > 0)].reset_index(drop=True)
    home_cols = [f"home_{i}" for i in range(1, 6)]
    away_cols = [f"away_{i}" for i in range(1, 6)]
    player_ids = sorted(set(valid[home_cols + away_cols].to_numpy().ravel()))
    n_players = len(player_ids)

    X, y_raw, poss_vec, age_vec, lev_vec = build_split_stint_design(valid, player_ids)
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
    if use_leverage:
        sample_weight = sample_weight * lev_vec

    # HIM v3 Night 2: decoupled alpha_off / alpha_def per external reviewer.
    # Backward-compat: alpha_off/alpha_def default None → use shared `alpha`.
    # When effective alphas differ, run two Ridge fits on the same X and
    # concatenate: off+hca from off model, def from def model.
    eff_alpha_off = alpha if alpha_off is None else alpha_off
    eff_alpha_def = alpha if alpha_def is None else alpha_def
    _np = len(player_ids)  # n_players (local; original var defined later in some fns)
    model = Ridge(alpha=eff_alpha_off, fit_intercept=False, solver="lsqr")
    model.fit(X, y_residual, sample_weight=sample_weight)
    if eff_alpha_off == eff_alpha_def:
        _combined_coef = model.coef_
    else:
        _model_def = Ridge(alpha=eff_alpha_def, fit_intercept=False, solver="lsqr")
        _model_def.fit(X, y_residual, sample_weight=sample_weight)
        _n2 = 2 * _np
        _combined_coef = np.concatenate([
            model.coef_[:_np],                # offensive coefs (alpha_off)
            _model_def.coef_[_np:_n2],        # defensive coefs (alpha_def)
            model.coef_[_n2:],                # HCA / trailing (alpha_off)
        ])
    beta_hat = beta_prior + _combined_coef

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



def fit_split_prior_rapm_multiyear(
    stints: pd.DataFrame,
    player_games: pd.DataFrame,
    spm_off_path: str = "app/public/spm_off_multiyear.joblib",
    spm_def_path: str = "app/public/spm_def_multiyear.joblib",
    multiyear_features_path: str = "app/public/spm_multiyear_features.json",
    prior_season: str | None = None,
    alpha: float = 2500.0,
    alpha_off: float | None = None,  # HIM v3 Night 2: if set, overrides alpha for offensive Ridge
    alpha_def: float | None = None,  # HIM v3 Night 2: if set, overrides alpha for defensive Ridge
    half_life_days: float = 30.0,  # HIM v3 Night 1: CV-tuned via sweep_half_life.py (Pearson_tot peaks at 30d)
    hca_prior: float = 1.25,
    use_leverage: bool = False,
    stat_half_life_days: float = 365.0,
) -> pd.DataFrame:
    """HIM v2 — split prior-informed RAPM with multi-year SPM prior.

    Differences from fit_split_prior_rapm (HIM v1):
      - Loads a pre-trained multi-year SPM model (from build_multiyear_spm.py)
      - For each current-season player, computes their prior from their
        LAST SEASON features (not current — avoids circularity)
      - Truly new players (no prior-season features) fall back to SPM applied
        to their current-season features

    Args:
        stints: current season's stints DataFrame
        player_games: current season's player_games DataFrame (used only for
            rookie-fallback feature construction)
        spm_off_path, spm_def_path: saved SPM models from build_multiyear_spm.py
        multiyear_features_path: saved per-season per-player features JSON
        prior_season: which season's features to use as the Bayesian-pure prior.
            Defaults to the second-to-last season listed in the saved features
            file (i.e., the "last" season from the current season's perspective).
        Other args: same as fit_split_prior_rapm.

    Returns:
        DataFrame with player_id, o_prior, d_prior, o_impact, d_impact,
        total_impact — same shape as fit_split_prior_rapm.
    """
    import json as _json
    import joblib as _joblib

    # Load trained multi-year SPM
    off_model = _joblib.load(spm_off_path)
    def_model = _joblib.load(spm_def_path)

    # Load per-season features saved by build_multiyear_spm
    feats_doc = _json.loads(open(multiyear_features_path).read())
    seasons_in_order = feats_doc.get("seasons", [])
    if prior_season is None:
        # Use the season just before the last in the training set.
        # Example: seasons = ["2025-26", "2026-27"] → prior_season = "2025-26"
        if len(seasons_in_order) >= 2:
            prior_season = seasons_in_order[-2]
        else:
            prior_season = seasons_in_order[0] if seasons_in_order else None
    if prior_season is None:
        raise ValueError("Cannot determine prior_season — specify explicitly.")

    all_rows = pd.DataFrame(feats_doc["rows"])
    prior_rows = all_rows.loc[all_rows["season"] == prior_season].copy()
    prior_rows = prior_rows.drop_duplicates(subset=["player_id"], keep="last")
    # Session 9 (Dec 30 2026) fix: skip players with weighted_poss < 100 to
    # zero_fallback. Prevents low-sample explosions (e.g., Lester Quinones with
    # near-zero poss producing tsa_per_100 in the billions) from poisoning
    # np.mean(off_preds) in the demean step downstream. Paired with the EB
    # smoothing on tsa_per_100 upstream in build_point_in_time_features.
    _WEIGHTED_POSS_FLOOR = 100.0
    _n_before = len(prior_rows)
    prior_rows = prior_rows.loc[prior_rows["weighted_poss"].fillna(0.0) >= _WEIGHTED_POSS_FLOOR]
    _n_after = len(prior_rows)
    if _n_before != _n_after:
        print(f"[multiyear-fit] dropped {_n_before - _n_after} low-sample players "
              f"(weighted_poss < {_WEIGHTED_POSS_FLOOR}) from prior_season={prior_season}")
    prior_feats_by_pid: dict[int, pd.Series] = {
        int(r["player_id"]): pd.Series({k: r.get(k) for k in FEATURE_COLS})
        for _, r in prior_rows.iterrows()
    }

    # Validate current season stints
    valid = stints.loc[(stints["home_poss"] > 0) & (stints["away_poss"] > 0)].reset_index(drop=True)
    home_cols = [f"home_{i}" for i in range(1, 6)]
    away_cols = [f"away_{i}" for i in range(1, 6)]
    player_ids = sorted(set(valid[home_cols + away_cols].to_numpy().ravel()))

    # Current-season features for rookie fallback
    current_feats_df = build_point_in_time_features(
        player_games, cutoff_days=0.0, stat_half_life_days=stat_half_life_days,
    )
    # Session 9: same guard for rookie_fallback.
    _n_cur_before = len(current_feats_df)
    current_feats_df = current_feats_df.loc[current_feats_df["weighted_poss"].fillna(0.0) >= _WEIGHTED_POSS_FLOOR]
    _n_cur_after = len(current_feats_df)
    if _n_cur_before != _n_cur_after:
        print(f"[multiyear-fit] dropped {_n_cur_before - _n_cur_after} low-sample "
              f"players (weighted_poss < {_WEIGHTED_POSS_FLOOR}) from rookie_fallback pool")
    current_feats_by_pid = {
        int(r["player_id"]): pd.Series({k: r.get(k) for k in FEATURE_COLS})
        for _, r in current_feats_df.iterrows()
    }

    # Build per-player feature matrix for prior application
    # Each row = the features we feed SPM for this player
    rows: list[pd.Series] = []
    source_tags: list[str] = []
    for pid in player_ids:
        if pid in prior_feats_by_pid:
            rows.append(prior_feats_by_pid[pid])
            source_tags.append("prior_season")
        elif pid in current_feats_by_pid:
            rows.append(current_feats_by_pid[pid])
            source_tags.append("rookie_fallback")
        else:
            rows.append(pd.Series({k: 0.0 for k in FEATURE_COLS}))
            source_tags.append("zero_fallback")
    feat_matrix = pd.DataFrame(rows, columns=FEATURE_COLS)
    # Any missing values (e.g. feature columns absent in old data) → 0
    feat_matrix = feat_matrix.fillna(0.0)

    # HIM v3: SPM models were trained on split O/D feature subsets.
    # Session 8: read trained feature list from model (handles Run B's 7-feature variant without KeyError).
    # Also if def_model uses sign-constrained Ridge (positive=True), apply same sign flip at inference.
    _def_scaler = def_model.named_steps.get("standardscaler") if hasattr(def_model, "named_steps") else None
    _def_cols_trained = (
        list(_def_scaler.feature_names_in_) if _def_scaler is not None and hasattr(_def_scaler, "feature_names_in_")
        else list(D_FEATURE_COLS)
    )
    _def_ridge = def_model.named_steps["ridge"] if hasattr(def_model, "named_steps") else None
    _def_needs_flip = bool(getattr(_def_ridge, "positive", False)) if _def_ridge is not None else False
    off_preds = off_model.predict(feat_matrix[O_FEATURE_COLS])
    _def_X_raw = feat_matrix[_def_cols_trained]
    _def_X = _apply_def_sign_flip(_def_X_raw) if _def_needs_flip else _def_X_raw
    def_preds = def_model.predict(_def_X)

    # Session 13 (Dec 31 2026): k_prior possession taper on d_prior only.
    # Shrinks d_prior toward 0 for low-possession players (Paul Reed slot).
    # Must come BEFORE the demean so the post-taper demean compensates for
    # the shift and keeps league-avg d_prior = 0.
    def_preds = _apply_kprior_taper_def(def_preds, player_ids, current_feats_df)

    # Demean: priors should average to zero across the league
    off_preds = off_preds - np.mean(off_preds)
    def_preds = def_preds - np.mean(def_preds)

    off_priors = dict(zip(player_ids, off_preds.astype(float)))
    def_priors = dict(zip(player_ids, def_preds.astype(float)))

    # Diagnostics
    n_prior = sum(1 for t in source_tags if t == "prior_season")
    n_rook  = sum(1 for t in source_tags if t == "rookie_fallback")
    n_zero  = sum(1 for t in source_tags if t == "zero_fallback")
    print(f"[multiyear-fit] priors sourced: prior_season={n_prior}, "
          f"rookie_fallback={n_rook}, zero_fallback={n_zero}")

    # Now run the current-season Ridge fit with these priors
    X, y_raw, poss_vec, age_vec, lev_vec = build_split_stint_design(valid, player_ids)
    lg_ortg = float(np.average(y_raw, weights=poss_vec))
    y_centered = y_raw - lg_ortg

    beta_prior = _make_beta_prior(player_ids, off_priors, def_priors, hca_prior=hca_prior)
    y_residual = y_centered - (X @ beta_prior)

    decay = np.exp(-np.log(2.0) * age_vec / half_life_days)
    sample_weight = poss_vec * decay
    if use_leverage:
        sample_weight = sample_weight * lev_vec

    # HIM v3 Night 2: decoupled alpha_off / alpha_def per external reviewer.
    # Backward-compat: alpha_off/alpha_def default None → use shared `alpha`.
    # When effective alphas differ, run two Ridge fits on the same X and
    # concatenate: off+hca from off model, def from def model.
    eff_alpha_off = alpha if alpha_off is None else alpha_off
    eff_alpha_def = alpha if alpha_def is None else alpha_def
    _np = len(player_ids)  # n_players (local; original var defined later in some fns)
    model = Ridge(alpha=eff_alpha_off, fit_intercept=False, solver="lsqr")
    model.fit(X, y_residual, sample_weight=sample_weight)
    if eff_alpha_off == eff_alpha_def:
        _combined_coef = model.coef_
    else:
        _model_def = Ridge(alpha=eff_alpha_def, fit_intercept=False, solver="lsqr")
        _model_def.fit(X, y_residual, sample_weight=sample_weight)
        _n2 = 2 * _np
        _combined_coef = np.concatenate([
            model.coef_[:_np],                # offensive coefs (alpha_off)
            _model_def.coef_[_np:_n2],        # defensive coefs (alpha_def)
            model.coef_[_n2:],                # HCA / trailing (alpha_off)
        ])
    beta_hat = beta_prior + _combined_coef

    n_players = len(player_ids)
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
            "prior_source": source_tags,
        })
        .sort_values("total_impact", ascending=False)
        .reset_index(drop=True)
    )



# ──────────────── v3: feature blending for veterans ────────────────

# Features that benefit from cross-season blending (rate-based stats that
# measure a player's intrinsic skill — stabilizes injury-shortened seasons)
_RATE_FEATURES_BLEND = [
    "tsa_per_100", "scoring_value_added", "ast_pct", "tov_pct",
    "stl_pct", "blk_pct", "dreb_pct", "oreb_pct", "three_par", "ftr",
    "astd_fg_pct", "pf_per_100", "deflections_per_100",
    "disruption_per_100",  # Session 12 (Dec 31 2026)
    # Session 14 (Dec 31 2026 PM): removed ts_pct (subsumed by
    # scoring_value_added which already contains ts_pct's signal as
    # scoring_value_added = tsa_per_100 * (ts_pct - lg_ts)).
]
# Features that should NOT blend across seasons (context that changes
# meaningfully year-to-year — use the most recent prior season only)
_CONTEXT_FEATURES_BLEND = ["mpg", "age", "age_sq"]


def build_blended_features(
    multiyear_features_path: str,
    target_season: str,
    half_life_days: float = 365.0,
) -> dict[int, dict[str, float]]:
    """Blend each player's prior-season features into a single feature vector.

    For rate features (TS%, usage, deflections, etc.): weighted average across
    all prior seasons, weight = weighted_poss × exp(-ln2 × years_before_target / half_life_yrs).
    For context features (age, age_sq, mpg): take from the most recent prior season.

    Only uses seasons STRICTLY BEFORE target_season (keeps the prior Bayesian-pure).

    Returns: {player_id: {feature_name: value}}
    """
    import json as _json
    from pathlib import Path as _Path
    feats_doc = _json.loads(_Path(multiyear_features_path).read_text())
    all_rows = pd.DataFrame(feats_doc["rows"])

    target_end_year = int(target_season.split("-")[0]) + 1
    all_rows["season_end_year"] = all_rows["season"].apply(
        lambda s: int(s.split("-")[0]) + 1
    )
    all_rows["years_before_target"] = target_end_year - all_rows["season_end_year"]

    # Only PRIOR seasons (years_before_target > 0). Bayesian-pure: don't use
    # target season's own features in its prior.
    prior_rows = all_rows.loc[all_rows["years_before_target"] > 0].copy()
    if prior_rows.empty:
        return {}

    # Recency decay in years → effective weight
    half_life_yrs = half_life_days / 365.25
    prior_rows["recency_decay"] = np.exp(
        -np.log(2.0) * prior_rows["years_before_target"] / half_life_yrs
    )
    prior_rows["blend_weight"] = prior_rows["weighted_poss"] * prior_rows["recency_decay"]

    blended: dict[int, dict[str, float]] = {}
    for pid, grp in prior_rows.groupby("player_id"):
        total_w = float(grp["blend_weight"].sum())
        if total_w <= 0:
            continue
        row: dict[str, float] = {}
        # Weighted average for rate features
        for feat in _RATE_FEATURES_BLEND:
            if feat in grp.columns:
                row[feat] = float((grp[feat] * grp["blend_weight"]).sum() / total_w)
            else:
                row[feat] = 0.0
        # Most-recent-season for context features
        most_recent = grp.loc[grp["years_before_target"].idxmin()]
        for feat in _CONTEXT_FEATURES_BLEND:
            val = most_recent.get(feat, 0.0)
            row[feat] = float(val) if val is not None and not pd.isna(val) else 0.0
        blended[int(pid)] = row
    return blended


def fit_split_prior_rapm_v3_blended(
    stints: pd.DataFrame,
    player_games: pd.DataFrame,
    target_season: str,
    spm_off_path: str = "app/public/spm_off_multiyear.joblib",
    spm_def_path: str = "app/public/spm_def_multiyear.joblib",
    multiyear_features_path: str = "app/public/spm_multiyear_features.json",
    alpha: float = 2500.0,
    alpha_off: float | None = None,  # HIM v3 Night 2: if set, overrides alpha for offensive Ridge
    alpha_def: float | None = None,  # HIM v3 Night 2: if set, overrides alpha for defensive Ridge
    half_life_days: float = 30.0,  # HIM v3 Night 1: CV-tuned via sweep_half_life.py (Pearson_tot peaks at 30d)
    hca_prior: float = 1.25,
    use_leverage: bool = False,
    stat_half_life_days: float = 365.0,
    blend_half_life_days: float = 365.0,
) -> pd.DataFrame:
    """HIM v3 — multi-year SPM applied to BLENDED prior-season features.

    Difference from v2: for veterans with 2+ prior seasons, compute a
    possession-weighted recency-decayed average of their rate features across
    all prior seasons. This stabilizes injury-shortened seasons (Wemby, Curry,
    Hali, Embiid in 2025-26) by anchoring their prior to their healthier
    career baseline.

    For players with ONLY 1 prior season (e.g., 2025 draftees in 2026-27), the
    "blended" features = that one season verbatim (identical to v2).

    For true rookies with NO prior seasons: fall back to SPM applied to current
    features (same as v2).

    Args:
        target_season: e.g. "2026-27" — tells build_blended_features which
            seasons count as "prior" (strictly older than target).
        blend_half_life_days: recency half-life in days for cross-season
            blending (separate from stat_half_life_days which is within-season).
    """
    import json as _json
    import joblib as _joblib

    off_model = _joblib.load(spm_off_path)
    def_model = _joblib.load(spm_def_path)

    # Build blended prior features for every player with any prior-season data
    blended = build_blended_features(
        multiyear_features_path, target_season,
        half_life_days=blend_half_life_days,
    )
    blended_feats_by_pid = {
        pid: pd.Series({k: feats.get(k, 0.0) for k in FEATURE_COLS})
        for pid, feats in blended.items()
    }

    valid = stints.loc[(stints["home_poss"] > 0) & (stints["away_poss"] > 0)].reset_index(drop=True)
    home_cols = [f"home_{i}" for i in range(1, 6)]
    away_cols = [f"away_{i}" for i in range(1, 6)]
    player_ids = sorted(set(valid[home_cols + away_cols].to_numpy().ravel()))

    # Rookie fallback features from current season
    current_feats_df = build_point_in_time_features(
        player_games, cutoff_days=0.0, stat_half_life_days=stat_half_life_days,
    )
    # Session 9: same guard for rookie_fallback.
    _n_cur_before = len(current_feats_df)
    current_feats_df = current_feats_df.loc[current_feats_df["weighted_poss"].fillna(0.0) >= _WEIGHTED_POSS_FLOOR]
    _n_cur_after = len(current_feats_df)
    if _n_cur_before != _n_cur_after:
        print(f"[multiyear-fit] dropped {_n_cur_before - _n_cur_after} low-sample "
              f"players (weighted_poss < {_WEIGHTED_POSS_FLOOR}) from rookie_fallback pool")
    current_feats_by_pid = {
        int(r["player_id"]): pd.Series({k: r.get(k) for k in FEATURE_COLS})
        for _, r in current_feats_df.iterrows()
    }

    rows: list[pd.Series] = []
    source_tags: list[str] = []
    n_blended_multiseason = 0
    for pid in player_ids:
        if pid in blended_feats_by_pid:
            rows.append(blended_feats_by_pid[pid])
            source_tags.append("blended_multi")
            n_blended_multiseason += 1
        elif pid in current_feats_by_pid:
            rows.append(current_feats_by_pid[pid])
            source_tags.append("rookie_fallback")
        else:
            rows.append(pd.Series({k: 0.0 for k in FEATURE_COLS}))
            source_tags.append("zero_fallback")
    feat_matrix = pd.DataFrame(rows, columns=FEATURE_COLS).fillna(0.0)

    # HIM v3: SPM models were trained on split O/D feature subsets.
    # Session 8: read trained feature list from model (handles Run B's 7-feature variant without KeyError).
    # Also if def_model uses sign-constrained Ridge (positive=True), apply same sign flip at inference.
    _def_scaler = def_model.named_steps.get("standardscaler") if hasattr(def_model, "named_steps") else None
    _def_cols_trained = (
        list(_def_scaler.feature_names_in_) if _def_scaler is not None and hasattr(_def_scaler, "feature_names_in_")
        else list(D_FEATURE_COLS)
    )
    _def_ridge = def_model.named_steps["ridge"] if hasattr(def_model, "named_steps") else None
    _def_needs_flip = bool(getattr(_def_ridge, "positive", False)) if _def_ridge is not None else False
    off_preds = off_model.predict(feat_matrix[O_FEATURE_COLS])
    _def_X_raw = feat_matrix[_def_cols_trained]
    _def_X = _apply_def_sign_flip(_def_X_raw) if _def_needs_flip else _def_X_raw
    def_preds = def_model.predict(_def_X)
    # Session 13 (Dec 31 2026): same k_prior taper as fit_split_prior_rapm_multiyear.
    def_preds = _apply_kprior_taper_def(def_preds, player_ids, current_feats_df)
    off_preds = off_preds - np.mean(off_preds)
    def_preds = def_preds - np.mean(def_preds)
    off_priors = dict(zip(player_ids, off_preds.astype(float)))
    def_priors = dict(zip(player_ids, def_preds.astype(float)))

    n_rook = sum(1 for t in source_tags if t == "rookie_fallback")
    n_zero = sum(1 for t in source_tags if t == "zero_fallback")
    print(f"[v3-blended-fit] priors sourced: blended_multi={n_blended_multiseason}, "
          f"rookie_fallback={n_rook}, zero_fallback={n_zero}")

    # Current-season Ridge fit (unchanged from v2)
    X, y_raw, poss_vec, age_vec, lev_vec = build_split_stint_design(valid, player_ids)
    lg_ortg = float(np.average(y_raw, weights=poss_vec))
    y_centered = y_raw - lg_ortg

    beta_prior = _make_beta_prior(player_ids, off_priors, def_priors, hca_prior=hca_prior)
    y_residual = y_centered - (X @ beta_prior)

    decay = np.exp(-np.log(2.0) * age_vec / half_life_days)
    sample_weight = poss_vec * decay
    if use_leverage:
        sample_weight = sample_weight * lev_vec

    # HIM v3 Night 2: decoupled alpha_off / alpha_def per external reviewer.
    # Backward-compat: alpha_off/alpha_def default None → use shared `alpha`.
    # When effective alphas differ, run two Ridge fits on the same X and
    # concatenate: off+hca from off model, def from def model.
    eff_alpha_off = alpha if alpha_off is None else alpha_off
    eff_alpha_def = alpha if alpha_def is None else alpha_def
    _np = len(player_ids)  # n_players (local; original var defined later in some fns)
    model = Ridge(alpha=eff_alpha_off, fit_intercept=False, solver="lsqr")
    model.fit(X, y_residual, sample_weight=sample_weight)
    if eff_alpha_off == eff_alpha_def:
        _combined_coef = model.coef_
    else:
        _model_def = Ridge(alpha=eff_alpha_def, fit_intercept=False, solver="lsqr")
        _model_def.fit(X, y_residual, sample_weight=sample_weight)
        _n2 = 2 * _np
        _combined_coef = np.concatenate([
            model.coef_[:_np],                # offensive coefs (alpha_off)
            _model_def.coef_[_np:_n2],        # defensive coefs (alpha_def)
            model.coef_[_n2:],                # HCA / trailing (alpha_off)
        ])
    beta_hat = beta_prior + _combined_coef

    n_players = len(player_ids)
    return (
        pd.DataFrame({
            "player_id": player_ids,
            "o_prior": beta_prior[:n_players],
            "d_prior": beta_prior[n_players : 2 * n_players],
            "o_impact": beta_hat[:n_players],
            "d_impact": beta_hat[n_players : 2 * n_players],
            "total_impact": beta_hat[:n_players] + beta_hat[n_players : 2 * n_players],
            "prior_source": source_tags,
        })
        .sort_values("total_impact", ascending=False)
        .reset_index(drop=True)
    )

