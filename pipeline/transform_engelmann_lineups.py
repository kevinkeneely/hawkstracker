"""
Aggregate per-lineup Hawks offensive/defensive ratings from Jeremias
Engelmann's possession-level CSVs (shipped Nov 20, 2026; approval to
use granted by Jerry via X DM on Nov 28). Writes
app/public/engelmann_lineups-<SEASON>.json.

DATA SNAPSHOT: Jerry confirmed on Nov 28 that the 2026-27 file does NOT
update through the season. This script produces a frozen snapshot of
the lineups data as of whenever Kevin last downloaded the ZIP (Nov 20
on first ship). Re-run manually if Jerry drops a new ZIP later; do not
wire into the daily cron.

ATTRIBUTION: see claude/engelmann-integration-plan.md for the canonical
credit lines required on every page that renders this data.

SCHEMA (season_<YYYY>.csv):
    A1..A5   away team player_ids on floor
    H1..H5   home team player_ids on floor
    PTS      points scored on this possession
    home_poss 1 if home had the ball, 0 if away
    period   quarter (1-4, 5+ OT)
    num      sequential possession in the game
    gameid   NBA 10-digit game id (matches ours exactly)
    date     YYYY-MM-DD
    season   end-year (2027 for 2026-27 season)

LINEUP EXTRACTION (for a Hawks lineup L = {5 player_ids}):
    - For each possession, check if L matches the 5-set on the H side
      or the A side.
    - If L on H side: home_poss=1 -> OFF for L, home_poss=0 -> DEF for L
    - If L on A side: home_poss=0 -> OFF for L, home_poss=1 -> DEF for L

RATING (standard):
    OffRtg = off_points / off_possessions * 100
    DefRtg = def_points / def_possessions * 100
    NetRtg = OffRtg - DefRtg

WHICH LINEUPS ARE "OURS":
    Any 5-set of player_ids where every player is on the current Hawks
    roster (from hawksData-<SEASON>.json). This includes lineups that
    only appear briefly — we filter in the frontend by poss count.
"""

import csv
import json
from collections import defaultdict
from pathlib import Path

from pipeline.config import SEASON, HAWKS_DATA_FILENAME

# NBA season convention: 2026-27 season's CSV is season_2027.csv (end-year).
def _season_file_year(season_str):
    """'2026-27' -> 2027."""
    start, suffix = season_str.split("-")
    start_year = int(start)
    return start_year + 1


ENGELMANN_DIR = Path("data/third-party/engelmann/matchupdata_2027")


def _current_hawks_ids(hawks_data_path):
    """Return the set of current Hawks player_ids from hawksData.json."""
    with open(hawks_data_path) as f:
        data = json.load(f)
    return {p["id"] for p in data.get("players", [])}


def _lineup_key(ids_tuple):
    """Canonical key for a 5-player lineup: sorted tuple of ints."""
    return tuple(sorted(int(x) for x in ids_tuple))


def aggregate_hawks_lineups(csv_path, hawks_ids):
    """Walk every possession; for each where one side is an all-Hawks
    5-man, accumulate possessions + points on that side. Returns a dict
    keyed by sorted-tuple lineup with off/def possessions + points + a
    snapshot of the game dates covered."""
    acc = defaultdict(lambda: {
        "off_poss": 0, "off_pts": 0,
        "def_poss": 0, "def_pts": 0,
        "games": set(),
        "min_date": None, "max_date": None,
    })

    with open(csv_path, newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            a_ids = _lineup_key([row[f"A{i}"] for i in range(1, 6)])
            h_ids = _lineup_key([row[f"H{i}"] for i in range(1, 6)])

            pts = int(row["PTS"])
            home_poss = int(row["home_poss"])
            date = row["date"]
            gameid = row["gameid"]

            # Only count a side if ALL 5 players are current Hawks
            a_is_hawks = all(pid in hawks_ids for pid in a_ids)
            h_is_hawks = all(pid in hawks_ids for pid in h_ids)

            for side_ids, is_hawks, side_had_ball in [
                (a_ids, a_is_hawks, home_poss == 0),
                (h_ids, h_is_hawks, home_poss == 1),
            ]:
                if not is_hawks:
                    continue
                entry = acc[side_ids]
                if side_had_ball:
                    entry["off_poss"] += 1
                    entry["off_pts"] += pts
                else:
                    entry["def_poss"] += 1
                    entry["def_pts"] += pts
                entry["games"].add(gameid)
                entry["min_date"] = date if entry["min_date"] is None else min(entry["min_date"], date)
                entry["max_date"] = date if entry["max_date"] is None else max(entry["max_date"], date)
    return acc


def _ratings(off_poss, off_pts, def_poss, def_pts):
    """Standard per-100 ratings. Returns (ORtg, DRtg, NetRtg) or Nones
    when there weren't any possessions on a side (shouldn't happen for
    a real lineup but guards against divide-by-zero on edge cases)."""
    off = (off_pts / off_poss * 100) if off_poss else None
    df  = (def_pts / def_poss * 100) if def_poss else None
    net = (off - df) if (off is not None and df is not None) else None
    return off, df, net


def build_output(acc, min_poss_total=20):
    """Shape the accumulator into the published JSON. Drops lineups
    below min_poss_total (off+def combined) — the long tail of 1- or
    2-possession "lineups" inflates the file with noise."""
    out_lineups = []
    max_date = None
    for lineup_key, entry in acc.items():
        total_poss = entry["off_poss"] + entry["def_poss"]
        if total_poss < min_poss_total:
            continue

        off_rtg, def_rtg, net_rtg = _ratings(
            entry["off_poss"], entry["off_pts"],
            entry["def_poss"], entry["def_pts"],
        )
        out_lineups.append({
            "lineup": list(lineup_key),
            "games": len(entry["games"]),
            "off_poss": entry["off_poss"],
            "off_pts":  entry["off_pts"],
            "def_poss": entry["def_poss"],
            "def_pts":  entry["def_pts"],
            "off_rating": round(off_rtg, 1) if off_rtg is not None else None,
            "def_rating": round(def_rtg, 1) if def_rtg is not None else None,
            "net_rating": round(net_rtg, 1) if net_rtg is not None else None,
            "first_date": entry["min_date"],
            "last_date":  entry["max_date"],
        })
        if max_date is None or (entry["max_date"] and entry["max_date"] > max_date):
            max_date = entry["max_date"]

    out_lineups.sort(key=lambda x: x["off_poss"] + x["def_poss"], reverse=True)
    return out_lineups, max_date


def run():
    season_year = _season_file_year(SEASON)
    csv_path = ENGELMANN_DIR / f"season_{season_year}.csv"
    if not csv_path.exists():
        raise FileNotFoundError(
            f"Engelmann CSV not found: {csv_path}. "
            "ZIP should be extracted to data/third-party/engelmann/matchupdata_2027/"
        )

    hawks_data_path = Path("app/public") / HAWKS_DATA_FILENAME
    hawks_ids = _current_hawks_ids(hawks_data_path)
    print(f"[engelmann-lineups] current Hawks roster: {len(hawks_ids)} players")

    print(f"[engelmann-lineups] reading {csv_path}...")
    acc = aggregate_hawks_lineups(csv_path, hawks_ids)
    print(f"[engelmann-lineups] accumulated {len(acc)} all-Hawks 5-man lineups "
          f"(any possession count)")

    lineups, snapshot_date = build_output(acc, min_poss_total=20)
    out_path = Path("app/public") / f"engelmann_lineups-{SEASON}.json"
    with open(out_path, "w") as f:
        json.dump({
            "season": SEASON,
            "source": "Jeremias Engelmann (@JerryEngelmann)",
            "source_shared_at": "2026-11-20",
            "snapshot_last_date": snapshot_date,
            "note": "Per-possession data shared by Engelmann; computed independently. "
                    "2026-27 is a snapshot that does not update through the season.",
            "min_poss_filter": 20,
            "lineups": lineups,
        }, f, indent=2)
    print(f"[engelmann-lineups] wrote {len(lineups)} lineups (>=20 poss) to {out_path}")
    print(f"[engelmann-lineups] snapshot covers games through {snapshot_date}")


if __name__ == "__main__":
    run()
