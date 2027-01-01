"""
Enrich each Hawks player in hawksData.json with their shooting tracking
stats (Catch & Shoot, Pull-Up, Contested, Uncontested) + league percentile
ranks.

ALSO writes per-team enriched files for all 30 teams (Dec 2 2026, Phase 1
of the league-wide pivot — see claude/league-wide-pivot-plan.md).

Reads: app/public/league_shooting_tracking-<SEASON>.json
Writes:
  - app/public/hawksData-<SEASON>.json (adds player.shooting_tracking for Hawks — unchanged behavior)
  - app/public/shooting_tracking/<team_id>-<SEASON>.json (NEW: per-team files)

For each Hawks player, adds a nested block mirroring the league file's
shape — four shot-type sub-blocks, each with 7 fields:

  player["shooting_tracking"] = {
    "cs":          { "fgm": {"value":.., "pctile":..}, ... 7 fields ... },
    "pullup":       { ... },
    "contested":    { ... },
    "uncontested":  { ... }
  }

Must run AFTER transform_tracking_shooting.py (writes the league file we
read) and after transform.py (writes the hawksData file we enrich).
"""

import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from pipeline.config import SEASON, HAWKS_DATA_FILENAME

HAWKS_DATA   = Path("app/public") / HAWKS_DATA_FILENAME
LEAGUE_FILE  = Path("app/public") / f"league_shooting_tracking-{SEASON}.json"
PER_TEAM_DIR = Path("app/public") / "shooting_tracking"

MIN_GP = 10  # Dec 2 2026: bumped from 5 (matches hustle + defense + playmaking)

SUB_BLOCKS = ["cs", "pullup", "contested", "uncontested"]
FIELDS     = ["fgm", "fga", "fg_pct", "efg_pct", "fg3m", "fg3a", "fg3_pct"]


def compute_percentile(value, pool: list) -> float | None:
    valid = [v for v in pool if v is not None]
    if not valid or value is None:
        return None
    below = sum(1 for v in valid if v < value)
    return round(below / len(valid), 4)


def build_block(league_player: dict, pool_by_field: dict) -> dict:
    """Build the nested shooting_tracking block for one player.

    Matches Hawks merge behavior: percentile computed against pool
    regardless of this player's own GP. Pool only includes MIN_GP
    qualifiers so percentiles are stable.
    """
    block = {}
    for sub_block in SUB_BLOCKS:
        source = league_player.get(sub_block, {})
        block[sub_block] = {}
        for field in FIELDS:
            value = source.get(field)
            pctile = compute_percentile(value, pool_by_field[sub_block][field])
            block[sub_block][field] = {"value": value, "pctile": pctile}
    return block


def write_per_team_files(all_players: list[dict], pool_by_field: dict) -> None:
    """Group all league players by team_id and write one file per team.

    Phase 1 of the league-wide pivot (Dec 2 2026). Same pattern as
    hustle, defense_tracking, playmaking_tracking.

    Note: no mpg field here — the raw shooting endpoints don't return MIN,
    matching the existing league shooting file's shape.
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
            "shooting_tracking": build_block(lp, pool_by_field),
        })

    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for team_id, players_list in by_team.items():
        players_list.sort(key=lambda p: (-(p.get("gp") or 0), p.get("name") or ""))
        out_path = PER_TEAM_DIR / f"{team_id}-{SEASON}.json"
        out_path.write_text(json.dumps({
            "season": SEASON,
            "team_id": team_id,
            "team_abbr": team_abbr_by_id.get(team_id),
            "generated_at": generated_at,
            "min_gp": MIN_GP,
            "players": players_list,
        }, indent=2))

    total_players = sum(len(p) for p in by_team.values())
    print(f"[hawks-shooting-tracking] wrote {len(by_team)} per-team files ({total_players} players) to {PER_TEAM_DIR}")


def run():
    if not LEAGUE_FILE.exists():
        raise FileNotFoundError(
            f"{LEAGUE_FILE} missing — run transform_tracking_shooting.py first"
        )

    league = json.loads(LEAGUE_FILE.read_text())
    all_players = league.get("players", [])

    pool = [p for p in all_players if (p.get("gp") or 0) >= MIN_GP]
    print(f"[hawks-shooting-tracking] percentile pool: {len(pool)} players with GP >= {MIN_GP}")

    # Pre-build pool value lists for every (sub_block, field) pair
    pool_by_field = {}
    for sub_block in SUB_BLOCKS:
        pool_by_field[sub_block] = {
            field: [p.get(sub_block, {}).get(field) for p in pool]
            for field in FIELDS
        }

    by_pid = {p["id"]: p for p in all_players}

    # ---- Hawks merge (unchanged behavior, still writes hawksData.json) ----
    hawks = json.loads(HAWKS_DATA.read_text())
    players = hawks.get("players", [])

    updated = 0
    missing = 0
    for player in players:
        league_player = by_pid.get(player["id"])
        if league_player is None:
            missing += 1
            continue
        player["shooting_tracking"] = build_block(league_player, pool_by_field)
        updated += 1

    HAWKS_DATA.write_text(json.dumps(hawks, indent=2))
    print(f"[hawks-shooting-tracking] updated {updated} Hawks players ({missing} missing from league file)")

    # ---- Phase 1 (Dec 2 2026): write per-team files for all 30 teams ----
    write_per_team_files(all_players, pool_by_field)


if __name__ == "__main__":
    run()
