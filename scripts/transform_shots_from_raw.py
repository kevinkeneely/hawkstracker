"""
One-off: transform raw shots_{pid}_*.json files on disk into
app/public/shots/{pid}-{season}.json (and data/shots/{pid}-{season}.json).

Bypasses transform_shots.py's dependency on league_base_*.json. Scans
raw files directly to derive player IDs and processes each. Produces
identical output format to transform_shots._transform_one().

Dec 29, 2026: written for HIM v3 historical shots backfill (2023-24,
2024-25) where league_base files don't exist on disk.
"""
import argparse
import json
import re
from pathlib import Path

FIELDS = {
    "LOC_X": "x",
    "LOC_Y": "y",
    "SHOT_MADE_FLAG": "made",
    "SHOT_TYPE": "type",
    "SHOT_DISTANCE": "dist",
    "SHOT_ZONE_BASIC": "zone",
    "GAME_ID": "game_id",
}


def transform_one(raw_path: Path) -> list[dict]:
    with open(raw_path) as f:
        raw = json.load(f)
    if "resultSets" not in raw:
        raise ValueError(f"{raw_path} not in get_dict() format (missing 'resultSets')")
    rs = raw["resultSets"][0]
    headers = rs["headers"]
    idx = {h: headers.index(h) for h in FIELDS.keys()}
    return [{out: row[idx[in_]] for in_, out in FIELDS.items()} for row in rs["rowSet"]]


def run(season: str):
    raw_dir = Path("data/raw") / season
    out_public = Path("app/public/shots")
    out_data = Path("data/shots")
    out_public.mkdir(parents=True, exist_ok=True)
    out_data.mkdir(parents=True, exist_ok=True)

    # Find all shot files and extract player IDs
    # Filename: shots_{player_id}_{YYYY-MM-DD}.json
    pid_to_latest = {}  # Keep only the newest file per player
    for p in raw_dir.glob("shots_*_*.json"):
        m = re.match(r"shots_(\d+)_(\d{4}-\d{2}-\d{2})\.json", p.name)
        if not m:
            continue
        pid = int(m.group(1))
        date = m.group(2)
        if pid not in pid_to_latest or date > pid_to_latest[pid][1]:
            pid_to_latest[pid] = (p, date)

    print(f"[transform-raw-shots] {season}: found {len(pid_to_latest)} unique players with shot files")

    total_shots = 0
    for i, (pid, (raw_path, _)) in enumerate(sorted(pid_to_latest.items()), 1):
        shots = transform_one(raw_path)
        total_shots += len(shots)
        for out_dir in (out_data, out_public):
            with open(out_dir / f"{pid}-{season}.json", "w") as f:
                json.dump(shots, f)
        if i % 100 == 0:
            print(f"  [{i}/{len(pid_to_latest)}] processed, {total_shots:,} shots so far")

    print(f"[transform-raw-shots] {season}: done. {len(pid_to_latest)} players, {total_shots:,} total shots")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", required=True, help="e.g. 2024-25")
    args = parser.parse_args()
    run(season=args.season)
