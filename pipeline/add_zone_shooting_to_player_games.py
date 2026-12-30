"""
Aggregate per-(player, game) shot zone counts from app/public/shots/
and add them to player_games-{season}.json.

New columns per row:
  rim_fga, rim_fgm             — Restricted Area (within ~4 ft)
  midrange_fga, midrange_fgm   — In The Paint (Non-RA) + Mid-Range (all non-rim 2P)
  corner3_fga, corner3_fgm     — Left + Right Corner 3

NBA.com zone labels used (from shots/{pid}-{season}.json 'zone' field):
  'Restricted Area'      -> rim
  'In The Paint (Non-RA)' -> midrange
  'Mid-Range'            -> midrange
  'Left Corner 3'        -> corner3
  'Right Corner 3'       -> corner3
  'Above the Break 3'    -> (not a new column; implicit via fg3a - corner3_fga)
  'Backcourt'            -> dropped (rare heaves)

Per-game attribution: shot.game_id joins to player_games.game_id. Every
shot a player took in a given game contributes to that game's row.

Players in player_games but with no shots file (or game with 0 shots)
get 0 for all six fields — correct, since 0 attempts means 0 counts.

Behavior:
  - Backs up the original player_games file to .json.bak (overwrites any prior .bak)
  - Writes updated file in-place
  - Prints coverage stats (how many rows got non-zero rim_fga, etc.)

Dec 29, 2026: HIM v3 feature prep (scope item #2).
"""
import argparse
import json
import shutil
from collections import defaultdict
from pathlib import Path

ZONE_MAP = {
    "Restricted Area":       "rim",
    "In The Paint (Non-RA)": "midrange",
    "Mid-Range":             "midrange",
    "Left Corner 3":         "corner3",
    "Right Corner 3":        "corner3",
    # "Above the Break 3" -> no column; implicit via fg3a - corner3_fga
    # "Backcourt" -> dropped
}

OUT_COLS = ["rim_fga", "rim_fgm", "midrange_fga", "midrange_fgm", "corner3_fga", "corner3_fgm"]


def run(season: str):
    pg_path = Path(f"app/public/player_games-{season}.json")
    shots_dir = Path("app/public/shots")

    if not pg_path.exists():
        raise FileNotFoundError(f"Missing: {pg_path}")

    # Backup
    bak_path = pg_path.with_suffix(".json.bak")
    shutil.copy2(pg_path, bak_path)
    print(f"[zone-join] {season}: backed up to {bak_path}")

    # Load player_games
    data = json.loads(pg_path.read_text())
    if not isinstance(data, dict) or "rows" not in data:
        raise ValueError(f"Expected {pg_path} to be a dict with 'rows' key")
    rows = data["rows"]

    # Load all shots for this season.
    # Build lookup: {(player_id, game_id): {rim_fga, rim_fgm, ...}}
    shot_files = sorted(shots_dir.glob(f"*-{season}.json"))
    print(f"[zone-join] {season}: found {len(shot_files)} shot files")

    per_game = defaultdict(lambda: {c: 0 for c in OUT_COLS})
    total_shots = 0
    dropped_backcourt = 0
    dropped_unknown = 0
    for sf in shot_files:
        # Filename: {player_id}-{season}.json
        try:
            pid = int(sf.name.split("-")[0])
        except ValueError:
            continue
        shots = json.loads(sf.read_text())
        for s in shots:
            total_shots += 1
            zone = s.get("zone", "")
            if zone == "Backcourt":
                dropped_backcourt += 1
                continue
            bucket = ZONE_MAP.get(zone)
            if bucket is None:
                if zone == "Above the Break 3":
                    continue  # expected skip
                dropped_unknown += 1
                continue
            gid = s.get("game_id")
            if gid is None:
                continue
            key = (pid, gid)
            per_game[key][f"{bucket}_fga"] += 1
            if s.get("made"):
                per_game[key][f"{bucket}_fgm"] += 1

    print(f"[zone-join] {season}: processed {total_shots:,} shots, "
          f"dropped {dropped_backcourt} backcourt + {dropped_unknown} unknown-zone")
    print(f"[zone-join] {season}: {len(per_game):,} unique (player, game) keys")

    # Check for pre-existing columns (idempotency)
    had_cols = sum(1 for r in rows[:100] if "rim_fga" in r) > 0
    if had_cols:
        print(f"[zone-join] {season}: WARN existing zone columns detected, overwriting")

    # Join: for every player_games row, lookup (pid, gid) in per_game; default 0
    joined = 0
    missing = 0
    for row in rows:
        key = (row["player_id"], row["game_id"])
        if key in per_game:
            for c in OUT_COLS:
                row[c] = per_game[key][c]
            joined += 1
        else:
            for c in OUT_COLS:
                row[c] = 0
            missing += 1

    # Write back
    data["rows"] = rows
    pg_path.write_text(json.dumps(data))
    size_mb = pg_path.stat().st_size / 1024 / 1024
    total = joined + missing
    print(f"[zone-join] {season}: {joined}/{total} rows matched a (player, game) shot key ({100*joined/total:.1f}%)")
    print(f"[zone-join] {season}: {missing} rows got zeros (0-shot games or players with no shot file)")
    print(f"[zone-join] {season}: wrote {pg_path} ({size_mb:.1f} MB)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", required=True, help="Season to process, e.g. 2024-25")
    args = parser.parse_args()
    run(season=args.season)
