"""
Add defensive tracking columns to player_games-{season}.json by joining
from league_defense_tracking-{season}.json.

New columns per row:
  d_fga       per-game FGA defended (season average, from tracking)
  d_fgm       per-game FGM allowed (season average, from tracking)
  d_exp_fgm   expected FGM if opponents shot at their season baseline
              (= d_fga * normal_fg_pct)

These are SEASON-level per-player averages applied to every (player, game)
row for that player. NBA tracking data isn't published per-game, so every
game Wemby played gets his season's d_fga = (whatever), not a per-game
value. The HIM SPM feature builder aggregates player_games to the season
level anyway, so this doesn't lose precision.

Players in player_games but not in league_defense_tracking (very low MP,
preseason-only, etc.) get None for all three fields. The SPM feature
builder is expected to handle None via fillna/dropna.

Behavior:
  - Backs up the original player_games file to .json.bak before writing.
  - Writes updated file in-place.
  - Prints join coverage stats.

Dec 29, 2026: HIM v3 feature prep (scope item #3).
"""
import argparse
import json
import shutil
from pathlib import Path


def run(season: str):
    pg_path = Path(f"app/public/player_games-{season}.json")
    dt_path = Path(f"app/public/league_defense_tracking-{season}.json")

    if not pg_path.exists():
        raise FileNotFoundError(f"Missing: {pg_path}")
    if not dt_path.exists():
        raise FileNotFoundError(f"Missing: {dt_path}")

    # Backup first (idempotent-ish: overwrites any previous .bak from this script)
    bak_path = pg_path.with_suffix(".json.bak")
    shutil.copy2(pg_path, bak_path)
    print(f"[def-tracking-join] {season}: backed up to {bak_path}")

    # Load
    data = json.loads(pg_path.read_text())
    defense = json.loads(dt_path.read_text())

    if not isinstance(data, dict) or "rows" not in data:
        raise ValueError(f"Expected {pg_path} to be a dict with 'rows' key; got {type(data).__name__}")
    rows = data["rows"]
    if not isinstance(rows, list):
        raise ValueError(f"Expected {pg_path}['rows'] to be a list; got {type(rows).__name__}")

    # Build lookup: {player_id: {d_fga, d_fgm, d_exp_fgm}}
    lookup = {}
    for p in defense["players"]:
        pid = p["id"]
        d = p["defense"]
        d_fga = d.get("d_fga")
        d_fgm = d.get("d_fgm")
        normal = d.get("normal_fg_pct")
        d_exp_fgm = (d_fga * normal) if (d_fga is not None and normal is not None) else None
        lookup[pid] = {
            "d_fga":     d_fga,
            "d_fgm":     d_fgm,
            "d_exp_fgm": d_exp_fgm,
        }

    # Check for pre-existing columns (idempotency: re-running is safe but we flag it)
    had_cols = sum(1 for r in rows[:100] if "d_fga" in r) > 0
    if had_cols:
        print(f"[def-tracking-join] {season}: WARN existing d_fga column detected, overwriting")

    # Join
    joined_count = 0
    missing_pids = set()
    for row in rows:
        pid = row["player_id"]
        if pid in lookup:
            row["d_fga"]     = lookup[pid]["d_fga"]
            row["d_fgm"]     = lookup[pid]["d_fgm"]
            row["d_exp_fgm"] = lookup[pid]["d_exp_fgm"]
            joined_count += 1
        else:
            row["d_fga"]     = None
            row["d_fgm"]     = None
            row["d_exp_fgm"] = None
            missing_pids.add(pid)

    # Write back
    data["rows"] = rows
    pg_path.write_text(json.dumps(data))

    total_rows = len(rows)
    joined_pct = 100.0 * joined_count / total_rows if total_rows else 0
    size_mb = pg_path.stat().st_size / 1024 / 1024
    missing_rows = total_rows - joined_count
    print(f"[def-tracking-join] {season}: {joined_count}/{total_rows} rows joined ({joined_pct:.1f}%)")
    print(f"[def-tracking-join] {season}: {missing_rows} rows had no tracking match ({len(missing_pids)} unique players)")
    print(f"[def-tracking-join] {season}: wrote {pg_path} ({size_mb:.1f} MB)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", required=True, help="Season to process, e.g. 2024-25")
    args = parser.parse_args()
    run(season=args.season)
