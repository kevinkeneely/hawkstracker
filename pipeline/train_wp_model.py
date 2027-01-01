"""
Train a Win Probability (WP) logistic-regression model from historical PBP.

Features (deliberately simple for v1 — no team strength):
    - margin_home         : scoreHome - scoreAway at the moment
    - time_remaining_sec  : seconds left in regulation
    - lead_per_sqrt_time  : margin_home / sqrt(time_remaining_sec + 1)
                            (captures "lead is safer as time runs down")

Target:
    - home_won            : 1 if home team won the game, else 0

Training sample construction:
    - Walk every completed game's PBP
    - At each scoring event (and each period-start marker), record one row
      with the current (margin, time_remaining) and the eventual home_won
    - Mirror each row with (-margin, time_remaining, home=0, won=1-y)
      so the model is symmetric by construction
    - Skip OT periods for training; the model returns 0.5 WP for tied OT
      and handles non-tied OT via the margin feature regardless

Output:
    app/public/wp_model.json
        {
          "model":  "logistic_regression_v1",
          "trained_on_seasons": ["2025-26"],
          "n_games": ...,
          "n_training_rows": ...,
          "features": ["margin_home", "time_remaining_sec", "lead_per_sqrt_time"],
          "intercept": float,
          "coef": [float, float, float],
          "val_log_loss": float,
          "val_brier": float
        }

Why log-reg and not something fancier? For leverage weighting we need a
*proxy* for "how decided is this game", not calibration-grade WP. Simple
logistic is explainable, trains in seconds, and the audit TODO in memory
flags adding team strength if a future version wants agent-grade WP.

Usage:
    python3 -m pipeline.train_wp_model                        # 2025-26 only
    python3 -m pipeline.train_wp_model --seasons 2025-26 2024-25
"""
import argparse
import json
import math
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss, brier_score_loss
from sklearn.model_selection import train_test_split

APP_PUBLIC = Path("app/public")
RAW_PBP = Path("data/raw/league_pbp")
PERIOD_SEC_REG = 720     # 12 minutes
# OT periods are 5 min each but we train on regulation only


def parse_clock(clock: str) -> float:
    """'PT12M00.00S' -> 720.0 (seconds remaining in the period)."""
    if not clock or not clock.startswith("PT"):
        return 0.0
    try:
        body = clock[2:]
        m_idx = body.index("M")
        minutes = float(body[:m_idx])
        seconds = float(body[m_idx + 1:].rstrip("S"))
        return minutes * 60.0 + seconds
    except (ValueError, IndexError):
        return 0.0


def extract_training_rows_for_game(pbp_json: dict) -> tuple[list[tuple[float, float, int]], int | None]:
    """Return (rows, home_won) for one game. Each row is
    (margin_home, time_remaining_sec, home_won_int)."""
    actions = pbp_json.get("game", {}).get("actions", [])
    if not actions:
        return [], None

    # Final margin from the last action with a nonzero score
    final_home = final_away = None
    for a in reversed(actions):
        sh = a.get("scoreHome")
        sa = a.get("scoreAway")
        try:
            sh_i, sa_i = int(sh), int(sa)
        except (TypeError, ValueError):
            continue
        if sh_i > 0 or sa_i > 0:
            final_home, final_away = sh_i, sa_i
            break
    if final_home is None or final_away is None or final_home == final_away:
        return [], None  # tie or unparseable — skip
    home_won = 1 if final_home > final_away else 0

    rows = []
    for a in actions:
        period = a.get("period") or 0
        if period < 1 or period > 4:
            continue  # regulation only for training
        try:
            sh, sa = int(a.get("scoreHome")), int(a.get("scoreAway"))
        except (TypeError, ValueError):
            continue
        clock_rem = parse_clock(a.get("clock", ""))
        if clock_rem <= 0.0 and period < 4:
            continue  # period-end markers with clock=0 are duplicated at next period start
        time_remaining_sec = (4 - period) * PERIOD_SEC_REG + clock_rem
        margin = sh - sa
        rows.append((margin, time_remaining_sec, home_won))

    return rows, home_won


def build_training_data(seasons: list[str]) -> tuple[np.ndarray, np.ndarray, int]:
    """Walk every PBP file for the given seasons; return (X, y, n_games)."""
    X_rows = []
    y_rows = []
    n_games = 0
    n_skipped = 0
    for season in seasons:
        season_dir = RAW_PBP / season
        if not season_dir.exists():
            print(f"[wp] season dir not found: {season_dir}")
            continue
        files = sorted(season_dir.glob("*.json"))
        print(f"[wp] {season}: {len(files)} PBP files")
        for i, p in enumerate(files, 1):
            if i % 200 == 0:
                print(f"[wp]   {i}/{len(files)}")
            try:
                pbp = json.loads(p.read_text())
            except Exception:
                n_skipped += 1
                continue
            rows, home_won = extract_training_rows_for_game(pbp)
            if home_won is None or not rows:
                n_skipped += 1
                continue
            n_games += 1
            for margin, trem, won in rows:
                # Original row
                X_rows.append((float(margin), float(trem),
                               margin / math.sqrt(trem + 1.0)))
                y_rows.append(won)
                # Mirrored row (flip sign of margin, flip outcome)
                X_rows.append((-float(margin), float(trem),
                               -margin / math.sqrt(trem + 1.0)))
                y_rows.append(1 - won)
    print(f"[wp] skipped {n_skipped} games (tie, parse error, or empty)")
    return np.array(X_rows), np.array(y_rows), n_games


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", nargs="+", default=["2025-26"])
    ap.add_argument("--out", default=str(APP_PUBLIC / "wp_model.json"))
    args = ap.parse_args()

    print(f"[wp] training on seasons: {args.seasons}")
    X, y, n_games = build_training_data(args.seasons)
    print(f"[wp] training rows: {len(X):,} (from {n_games:,} games, each row mirrored)")

    X_train, X_val, y_train, y_val = train_test_split(X, y, test_size=0.1, random_state=42)
    print(f"[wp] train: {len(X_train):,}  val: {len(X_val):,}")

    model = LogisticRegression(max_iter=1000, C=1.0)
    model.fit(X_train, y_train)

    probs_val = model.predict_proba(X_val)[:, 1]
    ll = log_loss(y_val, probs_val)
    br = brier_score_loss(y_val, probs_val)
    print(f"[wp] val log_loss: {ll:.4f}   brier: {br:.4f}")
    print(f"[wp] intercept: {float(model.intercept_[0]):+.4f}")
    for name, c in zip(["margin", "time_rem_sec", "lead/sqrt_t"], model.coef_[0]):
        print(f"[wp] coef[{name}]: {c:+.6f}")

    # Sanity checks at a few known states
    def wp(margin, trem):
        feats = np.array([[margin, trem, margin / math.sqrt(trem + 1.0)]])
        return float(model.predict_proba(feats)[0, 1])
    print("[wp] sanity:")
    print(f"       tied, 24 min left -> WP={wp(0, 24*60):.3f}  (should be ~.5)")
    print(f"       home +10, 2 min left -> WP={wp(10, 120):.3f}  (should be ~.95+)")
    print(f"       home -10, 2 min left -> WP={wp(-10, 120):.3f}  (should be ~.05-)")
    print(f"       home +5, 10 sec -> WP={wp(5, 10):.3f}  (should be ~.99)")
    print(f"       home +3, 30 sec -> WP={wp(3, 30):.3f}  (close to 1 but not lock)")

    out = {
        "model": "logistic_regression_v1",
        "trained_on_seasons": args.seasons,
        "n_games": n_games,
        "n_training_rows": int(len(X)),
        "features": ["margin_home", "time_remaining_sec", "lead_per_sqrt_time"],
        "intercept": float(model.intercept_[0]),
        "coef": [float(c) for c in model.coef_[0]],
        "val_log_loss": float(ll),
        "val_brier": float(br),
        "generated_at_utc": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).replace(tzinfo=None).isoformat() + "Z",
    }
    Path(args.out).write_text(json.dumps(out, indent=2))
    print(f"[wp] wrote {args.out}")


if __name__ == "__main__":
    main()
