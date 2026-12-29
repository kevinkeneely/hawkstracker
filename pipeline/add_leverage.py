"""
Attach win-probability (wp_start) and leverage weight (w_lev) to every stint.

Reads:
  app/public/wp_model.json      (from pipeline.train_wp_model)
  app/public/stints-<season>.json

Writes back the same stints-<season>.json with two new per-stint columns:
  wp_start  : float in (0, 1) — home-team win probability at stint start
  w_lev     : float in [w_min, 1.0] — leverage weight for RAPM sample_weight

Leverage curve (smoothstep taper per the Dec 28 brainstorm — see
/topics/metrics-research.md Session 3 Step 2 TODO list):

  d = 2 * |wp_start - 0.5|              # 0 at toss-up, 1 at lock
  if d <= 0.80:    w_lev = 1.00         # normal + clutch minutes
  if d >= 0.96:    w_lev = 0.15         # garbage time
  else: smoothstep from 1.0 down to 0.15 across d in [0.80, 0.96]

Why 0.80/0.96? Those are 2*|wp - 0.5| for WP = 0.90 and WP = 0.98
respectively — the brainstorm's boundary numbers. Within [0.10, 0.90]
WP (normal + clutch), everything gets full weight; past 0.98 WP
(garbage) stays at 0.15.

Usage:
  python3 -m pipeline.add_leverage --season 2026-27
  python3 -m pipeline.add_leverage --seasons 2026-27 2025-26
"""
import argparse
import json
import math
from pathlib import Path

APP_PUBLIC = Path("app/public")
WP_MODEL_PATH = APP_PUBLIC / "wp_model.json"

# Leverage curve parameters
LEV_FULL_D   = 0.80   # |d| ≤ 0.80 (WP in [0.10, 0.90]) → full weight
LEV_FLOOR_D  = 0.96   # |d| ≥ 0.96 (WP outside [0.02, 0.98]) → floor
LEV_FLOOR_W  = 0.15   # minimum weight for garbage time


def load_wp_model(path: Path) -> dict:
    """Load trained WP logistic regression (intercept + 3 coefs)."""
    if not path.exists():
        raise FileNotFoundError(f"WP model not found at {path} — run pipeline.train_wp_model first")
    return json.loads(path.read_text())


def wp_from_state(margin: float, time_remaining_sec: float, model: dict) -> float:
    """Return P(home wins) given current margin and time remaining.

    Features must match train_wp_model.py exactly:
      [margin, time_remaining_sec, margin / sqrt(time_remaining_sec + 1)]
    """
    f1 = float(margin)
    f2 = float(time_remaining_sec)
    f3 = f1 / math.sqrt(f2 + 1.0)
    z = model["intercept"] + model["coef"][0] * f1 + model["coef"][1] * f2 + model["coef"][2] * f3
    # Numerically stable sigmoid
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    else:
        ez = math.exp(z)
        return ez / (1.0 + ez)


def leverage_from_wp(wp: float) -> float:
    """Smoothstep taper from 1.0 at |d| = 0.80 to LEV_FLOOR_W at |d| = 0.96."""
    d = 2.0 * abs(wp - 0.5)
    if d <= LEV_FULL_D:
        return 1.0
    if d >= LEV_FLOOR_D:
        return LEV_FLOOR_W
    # Smoothstep interpolation: 3t² - 2t³
    t = (d - LEV_FULL_D) / (LEV_FLOOR_D - LEV_FULL_D)
    s = t * t * (3.0 - 2.0 * t)
    return 1.0 - s * (1.0 - LEV_FLOOR_W)


def enrich_stints(stints_doc: dict, model: dict) -> dict:
    """Walk every stint; add wp_start and w_lev. Returns the same dict."""
    stints = stints_doc.get("stints", [])
    n_added = 0
    n_missing_state = 0
    # Distribution tracking for the summary
    buckets = {"full (w_lev=1.0)": 0, "mid (0.15<w<1.0)": 0, "floor (0.15)": 0}
    for s in stints:
        margin = s.get("margin_start")
        trem = s.get("time_remaining_sec")
        if margin is None or trem is None:
            n_missing_state += 1
            s["wp_start"] = 0.5
            s["w_lev"] = 1.0  # safe fallback: full weight if state is unknown
            continue
        wp = wp_from_state(margin, trem, model)
        s["wp_start"] = round(wp, 4)
        s["w_lev"] = round(leverage_from_wp(wp), 4)
        n_added += 1
        if s["w_lev"] >= 0.999:
            buckets["full (w_lev=1.0)"] += 1
        elif s["w_lev"] <= 0.151:
            buckets["floor (0.15)"] += 1
        else:
            buckets["mid (0.15<w<1.0)"] += 1

    stints_doc.setdefault("leverage", {})
    stints_doc["leverage"] = {
        "n_stints_with_leverage": n_added,
        "n_stints_missing_state": n_missing_state,
        "buckets": buckets,
        "wp_model": {
            "intercept": model["intercept"],
            "coef": model["coef"],
            "trained_on_seasons": model["trained_on_seasons"],
            "val_log_loss": model.get("val_log_loss"),
            "val_brier": model.get("val_brier"),
        },
        "curve": {
            "shape": "smoothstep",
            "full_weight_until_d": LEV_FULL_D,   # WP ∈ [0.10, 0.90]
            "floor_from_d": LEV_FLOOR_D,         # WP outside [0.02, 0.98]
            "floor_weight": LEV_FLOOR_W,
        },
    }
    return stints_doc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season")
    ap.add_argument("--seasons", nargs="+")
    ap.add_argument("--wp-model", default=str(WP_MODEL_PATH))
    args = ap.parse_args()

    model = load_wp_model(Path(args.wp_model))
    print(f"[leverage] loaded WP model trained on {model['trained_on_seasons']} "
          f"(val_brier={model.get('val_brier', 0):.4f})")

    seasons = args.seasons or ([args.season] if args.season else [])
    if not seasons:
        print("[leverage] specify --season or --seasons")
        return

    for season in seasons:
        path = APP_PUBLIC / f"stints-{season}.json"
        if not path.exists():
            print(f"[leverage] SKIP {season}: {path} not found")
            continue
        print(f"[leverage] {season}: reading {path}")
        doc = json.loads(path.read_text())
        enrich_stints(doc, model)
        path.write_text(json.dumps(doc))
        lev = doc["leverage"]
        total = sum(lev["buckets"].values())
        print(f"[leverage] {season}: enriched {lev['n_stints_with_leverage']:,} stints "
              f"({lev['n_stints_missing_state']:,} missing state)")
        if total > 0:
            for name, n in lev["buckets"].items():
                pct = 100.0 * n / total
                print(f"             {name:<22s} {n:>6,}  ({pct:5.1f}%)")


if __name__ == "__main__":
    main()
