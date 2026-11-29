"""
Compute per-player RAPM (Regularized Adjusted Plus-Minus) from Jeremias
Engelmann's possession CSVs. Writes app/public/engelmann_rapm-<window>.json.

ATTRIBUTION: see claude/engelmann-integration-plan.md. Every page rendering
this data needs the credit line.

DATA STALENESS: Jerry confirmed the 2026-27 file is a frozen snapshot
(Nov 15). Current-season (1-year) RAPM reflects that snapshot and won't
update through the season. Multi-year windows are more robust to this —
3-year pulls 2024-25 + 2025-26 + 2026-27 together, so the stale current
season is a small fraction of the total possession pool.

MATH (Basketball Reference / Jeremias Engelmann / ESPN RPM convention):

For each possession we have 5 offensive players, 5 defensive players, and
the points scored. Build a sparse matrix X with one row per possession and
2*N columns (one off column + one def column per player):

    X[possession, off_col_for_p]  = +1 if player p was on offense
    X[possession, def_col_for_p]  = -1 if player p was on defense
    y[possession]                 = points * 100  (scaled per-possession)

Fit: Ridge(alpha=2000).fit(X, y)

The off-column coefficients are offensive RAPM per player (per-100 poss,
positive = good). The def-column coefficients are defensive RAPM
(positive = good defense; we negate the sign convention because X has -1
on defense, so Ridge naturally gives "stopping points per 100" with the
right orientation).

ALPHA CHOICE: 2000 is the community default for modern full-season NBA
data. For historical seasons with lower coverage, 500 is also seen. We
use 2000; re-tune if output looks obviously wrong.

QUALIFIER: ≥500 possessions in the window to get a percentile rank. Players
below that get a RAPM number but no pctile (sample too thin).

USAGE:
    python3 -m pipeline.compute_rapm --window 2026-27
    python3 -m pipeline.compute_rapm --window 3yr --through 2026-27
    python3 -m pipeline.compute_rapm --all  # does both 1yr-current and 3yr-rolling
"""

import argparse
import csv
import json
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.sparse import csr_matrix
from sklearn.linear_model import Ridge

from pipeline.config import SEASON

ENGELMANN_DIR = Path("data/third-party/engelmann/matchupdata_2027")
ALPHA = 2000.0
MIN_POSS_FOR_PCTILE = 500


def _season_file_year(season_str):
    """'2026-27' -> 2027 (CSV uses end-year)."""
    start, _ = season_str.split("-")
    return int(start) + 1


def _window_seasons(window_type, through_season):
    """Return the list of season strings covered by a window.
    window_type: '1yr' or '3yr'.
    through_season: '2026-27' etc."""
    if window_type == "1yr":
        return [through_season]
    elif window_type == "3yr":
        end_year = int(through_season.split("-")[0])  # 2026
        return [f"{y}-{str(y + 1)[-2:]}" for y in range(end_year - 2, end_year + 1)]
    elif window_type == "5yr":
        end_year = int(through_season.split("-")[0])
        return [f"{y}-{str(y + 1)[-2:]}" for y in range(end_year - 4, end_year + 1)]
    raise ValueError(f"unknown window_type {window_type}")


def load_possessions(seasons):
    """Load possession rows from one or more season CSVs into memory.
    Returns a list of dicts. Each dict has off_ids, def_ids, pts, season."""
    rows = []
    for s in seasons:
        year = _season_file_year(s)
        csv_path = ENGELMANN_DIR / f"season_{year}.csv"
        if not csv_path.exists():
            print(f"[compute-rapm] WARNING: {csv_path} missing — skipping {s}")
            continue
        print(f"[compute-rapm] reading {csv_path}...")
        with open(csv_path, newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                a_ids = [int(row[f"A{i}"]) for i in range(1, 6)]
                h_ids = [int(row[f"H{i}"]) for i in range(1, 6)]
                pts = int(row["PTS"])
                home_poss = int(row["home_poss"])
                if home_poss == 1:
                    # Home has the ball; home is offense
                    rows.append({"off_ids": h_ids, "def_ids": a_ids, "pts": pts, "season": s})
                else:
                    rows.append({"off_ids": a_ids, "def_ids": h_ids, "pts": pts, "season": s})
    print(f"[compute-rapm] loaded {len(rows):,} total possessions across {len(seasons)} season(s)")
    return rows


def fit_rapm(possessions, alpha=ALPHA):
    """Fit RAPM on a list of possession dicts. Returns dict keyed by player_id
    with off_rapm, def_rapm, total_rapm, possessions_played."""
    # 1) Build player vocabulary — every player that appears on either side
    all_ids = set()
    for p in possessions:
        all_ids.update(p["off_ids"])
        all_ids.update(p["def_ids"])
    player_ids = sorted(all_ids)
    id_to_idx = {pid: i for i, pid in enumerate(player_ids)}
    n_players = len(player_ids)
    print(f"[compute-rapm] {n_players} unique players in window")

    # 2) Build sparse matrix X and target y
    # Each row: n_players offensive cols + n_players defensive cols
    n_rows = len(possessions)
    n_cols = 2 * n_players

    # Pre-allocate CSR data arrays (10 nonzeros per row — 5 off + 5 def)
    data_arr = []
    indices = []
    indptr = [0]
    y_arr = np.zeros(n_rows, dtype=np.float64)
    poss_count = defaultdict(int)  # per-player possession count for qualifier

    for row_idx, p in enumerate(possessions):
        for pid in p["off_ids"]:
            data_arr.append(+1.0)
            indices.append(id_to_idx[pid])  # 0..n_players-1 for offense
            poss_count[pid] += 1
        for pid in p["def_ids"]:
            data_arr.append(-1.0)  # negative sign so Ridge's coefficient reads as "good defense = positive"
            indices.append(n_players + id_to_idx[pid])  # n_players..2*n_players-1 for defense
            poss_count[pid] += 1
        indptr.append(len(data_arr))
        y_arr[row_idx] = p["pts"] * 100.0  # scale to per-100 possessions

    X = csr_matrix((data_arr, indices, indptr), shape=(n_rows, n_cols), dtype=np.float64)
    print(f"[compute-rapm] X: {X.shape}, nnz: {X.nnz}, y: {y_arr.shape}")

    # 3) Fit Ridge regression
    t0 = time.time()
    print(f"[compute-rapm] fitting Ridge(alpha={alpha})...")
    model = Ridge(alpha=alpha, fit_intercept=True, solver="auto")
    model.fit(X, y_arr)
    print(f"[compute-rapm] fit done in {time.time() - t0:.1f}s")

    # 4) Extract per-player coefficients
    off_coefs = model.coef_[:n_players]
    def_coefs = model.coef_[n_players:]
    # SIGN CONVENTION: X encodes defense as -1 (not +1). When a good defender
    # is on the floor, y (points allowed on that possession) goes DOWN. Ridge
    # fits y ~ -1 * b[def_p], so for y to go down, b[def_p] must be POSITIVE.
    # => The raw coefficient is already on the "good defense = positive" scale
    # that matches ESPN RPM convention. Do NOT flip (an earlier version did
    # a redundant `def_coefs = -def_coefs` which backwards-inverted every
    # elite defender — Dyson Daniels showed as 1st percentile defense).

    out = {}
    for pid, idx in id_to_idx.items():
        off = float(off_coefs[idx])
        df_ = float(def_coefs[idx])
        out[pid] = {
            "player_id":           pid,
            "off_rapm":            round(off, 2),
            "def_rapm":            round(df_, 2),
            "total_rapm":          round(off + df_, 2),
            "possessions_played":  poss_count[pid],
        }
    return out


def _percentiles(rapm_dict, min_poss):
    """Compute percentile rank per stat (off/def/total) among players with
    >=min_poss possessions. Returns updated dict with _pctile fields."""
    qualified = [v for v in rapm_dict.values() if v["possessions_played"] >= min_poss]
    print(f"[compute-rapm] {len(qualified)} players qualified (>={min_poss} poss) for pctiles")
    if not qualified:
        return rapm_dict

    for stat in ("off_rapm", "def_rapm", "total_rapm"):
        vals = sorted([q[stat] for q in qualified])
        n = len(vals)
        for pid, v in rapm_dict.items():
            if v["possessions_played"] < min_poss:
                v[f"{stat}_pctile"] = None
                continue
            # Share of pool strictly less than this value
            rank = sum(1 for x in vals if x < v[stat])
            v[f"{stat}_pctile"] = round(rank / n, 3)
    return rapm_dict


def compute_window(window_type, through_season):
    """Compute RAPM for one window and write its JSON output."""
    seasons = _window_seasons(window_type, through_season)
    possessions = load_possessions(seasons)
    if not possessions:
        print(f"[compute-rapm] no possessions for window {window_type} through {through_season}")
        return

    rapm_dict = fit_rapm(possessions)
    rapm_dict = _percentiles(rapm_dict, min_poss=MIN_POSS_FOR_PCTILE)

    # Sort by total_rapm desc for readability in the JSON file
    sorted_players = sorted(rapm_dict.values(), key=lambda v: v["total_rapm"], reverse=True)

    out_name = f"engelmann_rapm-{window_type}-{through_season}.json"
    out_path = Path("app/public") / out_name
    with open(out_path, "w") as f:
        json.dump({
            "window":              window_type,
            "through_season":      through_season,
            "seasons_included":    seasons,
            "alpha":               ALPHA,
            "min_poss_for_pctile": MIN_POSS_FOR_PCTILE,
            "n_possessions":       len(possessions),
            "n_players":           len(rapm_dict),
            "source":              "Jeremias Engelmann (@JerryEngelmann)",
            "source_shared_at":    "2026-11-20",
            "snapshot_note":       "Current-season data reflects the Nov 2026 snapshot and does not update through the season.",
            "players":             sorted_players,
        }, f, indent=2)
    print(f"[compute-rapm] wrote {out_name} ({len(sorted_players)} players)")


def main():
    parser = argparse.ArgumentParser(description="Compute RAPM from Engelmann possession data.")
    parser.add_argument("--window", choices=["1yr", "3yr", "5yr"], help="Window length")
    parser.add_argument("--through", default=SEASON, help="Last season in window (e.g. 2026-27)")
    parser.add_argument("--all", action="store_true", help="Compute 1yr + 3yr for current")
    args = parser.parse_args()

    if args.all:
        for w in ("1yr", "3yr"):
            compute_window(w, args.through)
    elif args.window:
        compute_window(args.window, args.through)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
