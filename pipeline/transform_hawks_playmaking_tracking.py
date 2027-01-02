"""
Enrich each Hawks player in hawksData.json with their playmaking tracking
stats (drives, passing, possessions) + league percentile ranks.

ALSO writes per-team enriched files for all 30 teams (Dec 2 2026, Phase 1
of the league-wide pivot — see claude/league-wide-pivot-plan.md).

Reads: app/public/league_playmaking_tracking-<SEASON>.json
Writes:
  - app/public/hawksData-<SEASON>.json (adds player.playmaking_tracking for Hawks — unchanged behavior)
  - app/public/playmaking_tracking/<team_id>-<SEASON>.json (NEW: per-team files)

For each Hawks player, adds a nested block mirroring the league file's shape:

  player["playmaking_tracking"] = {
    "drives":       { "drives": {"value":.., "pctile":..}, ... 7 fields ... },
    "passing":      { ... 5 fields ... },
    "possessions":  { ... 8 fields ... }
  }

Must run AFTER transform_tracking_playmaking.py (writes the league file
we read) and after transform.py (writes the hawksData file we enrich).
"""

import argparse
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from pipeline.config import SEASON, HAWKS_DATA_FILENAME

HAWKS_DATA   = Path("app/public") / HAWKS_DATA_FILENAME
LEAGUE_FILE  = Path("app/public") / f"league_playmaking_tracking-{SEASON}.json"
PER_TEAM_DIR = Path("app/public") / "playmaking_tracking"

MIN_GP = 10  # Dec 2 2026: bumped from 5 (now 20+ games into season; matches hustle + defense_tracking)

# For each sub-block, which fields to pull across and percentile.
SUB_BLOCKS = {
    "drives": [
        "drives", "drive_fgm", "drive_fga", "drive_fg_pct",
        "drive_pts", "drive_ast", "drive_tov",
    ],
    "passing": [
        "passes_made", "passes_received", "potential_ast",
        "ast_points_created", "ast_to_pass_pct",
    ],
    "possessions": [
        "touches", "front_ct_touches", "time_of_poss", "avg_sec_per_touch",
        "pts_per_touch", "elbow_touches", "post_touches", "paint_touches",
    ],
}


def compute_percentile(value, pool: list) -> float | None:
    valid = [v for v in pool if v is not None]
    if not valid or value is None:
        return None
    below = sum(1 for v in valid if v < value)
    return round(below / len(valid), 4)


def build_block(league_player: dict, pool_by_field: dict) -> dict:
    """Build the nested playmaking_tracking {drives, passing, possessions}
    block for one player. Matches Hawks merge behavior — percentile
    computed against pool regardless of this player's own GP.
    """
    block = {}
    for sub_block, fields in SUB_BLOCKS.items():
        source = league_player.get(sub_block, {})
        block[sub_block] = {}
        for field in fields:
            value = source.get(field)
            pctile = compute_percentile(value, pool_by_field[sub_block][field])
            block[sub_block][field] = {"value": value, "pctile": pctile}
    return block


def write_per_team_files(all_players: list[dict], pool_by_field: dict, season: str = SEASON) -> None:
    """Group all league players by team_id and write one file per team.

    Phase 1 of the league-wide pivot (Dec 2 2026). Same pattern as
    hustle/<team_id>-<SEASON>.json and defense_tracking/<team_id>-<SEASON>.json.
    """
    PER_TEAM_DIR.mkdir(parents=True, exist_ok=True)
    by_team = defaultdict(list)
    team_abbr_by_id = {}

    for lp in all_players:
        team_id = lp.get("team_id")
        if not team_id:
            continue
        team_abbr_by_id.setdefault(team_id, lp.get("team"))
        by_team[team_id].append({
            "id":   lp.get("id"),
            "name": lp.get("name"),
            "gp":   lp.get("gp"),
            "mpg":  lp.get("mpg"),
            "playmaking_tracking": build_block(lp, pool_by_field),
        })

    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for team_id, players_list in by_team.items():
        players_list.sort(key=lambda p: (-(p.get("gp") or 0), p.get("name") or ""))
        out_path = PER_TEAM_DIR / f"{team_id}-{season}.json"
        out_path.write_text(json.dumps({
            "season": season,
            "team_id": team_id,
            "team_abbr": team_abbr_by_id.get(team_id),
            "generated_at": generated_at,
            "min_gp": MIN_GP,
            "players": players_list,
        }, indent=2))

    total_players = sum(len(p) for p in by_team.values())
    print(f"[hawks-playmaking-tracking] wrote {len(by_team)} per-team files ({total_players} players) to {PER_TEAM_DIR}")


def run(season: str = SEASON):
    league_file = Path("app/public") / f"league_playmaking_tracking-{season}.json"
    hawks_data_path = Path("app/public") / f"hawksData-{season}.json"
    if not league_file.exists():
        raise FileNotFoundError(
            f"{league_file} missing — run transform_tracking_playmaking.py first"
        )

    league = json.loads(league_file.read_text())
    all_players = league.get("players", [])

    pool = [p for p in all_players if (p.get("gp") or 0) >= MIN_GP]
    print(f"[hawks-playmaking-tracking] percentile pool: {len(pool)} players with GP >= {MIN_GP}")

    # Pre-build per-field pool values for each sub-block
    pool_by_field = {}
    for sub_block, fields in SUB_BLOCKS.items():
        pool_by_field[sub_block] = {
            field: [p.get(sub_block, {}).get(field) for p in pool]
            for field in fields
        }

    by_pid = {p["id"]: p for p in all_players}

    # ---- Hawks merge (unchanged behavior, still writes hawksData.json) ----
    hawks = json.loads(hawks_data_path.read_text())
    players = hawks.get("players", [])

    updated = 0
    missing = 0
    for player in players:
        league_player = by_pid.get(player["id"])
        if league_player is None:
            missing += 1
            continue
        player["playmaking_tracking"] = build_block(league_player, pool_by_field)
        updated += 1

    hawks_data_path.write_text(json.dumps(hawks, indent=2))
    print(f"[hawks-playmaking-tracking] updated {updated} Hawks players ({missing} missing from league file)")

    # ---- Phase 1 (Dec 2 2026): write per-team files for all 30 teams ----
    write_per_team_files(all_players, pool_by_field, season=season)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Merge playmaking tracking into hawksData for a season.")
    parser.add_argument(
        "--season",
        default=SEASON,
        metavar="YYYY-YY",
        help=f"Season to transform (default: {SEASON} from pipeline.config).",
    )
    args = parser.parse_args()
    run(season=args.season)
