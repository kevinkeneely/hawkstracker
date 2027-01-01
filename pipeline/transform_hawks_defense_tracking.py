"""
Enrich each Hawks player in hawksData.json with their defensive tracking
stats (defensive FG% allowed) + league percentile ranks.

ALSO writes per-team enriched files for all 30 teams (Dec 2 2026, Phase 1
of the league-wide pivot — see claude/league-wide-pivot-plan.md).

Reads: app/public/league_defense_tracking-<SEASON>.json
Writes:
  - app/public/hawksData-<SEASON>.json (adds player.defense_tracking for Hawks — unchanged behavior)
  - app/public/defense_tracking/<team_id>-<SEASON>.json (NEW: per-team files)

For each Hawks player, adds a nested block:

  player["defense_tracking"] = {
    "d_fgm":          {"value": ..., "pctile": ...},
    "d_fga":          {"value": ..., "pctile": ...},
    "d_fg_pct":       {"value": ..., "pctile": ...},
    "normal_fg_pct":  {"value": ..., "pctile": ...},
    "pct_plusminus":  {"value": ..., "pctile": ...}
  }

Percentiles are computed vs the league pool (players with G >= MIN_GP).
The frontend decides direction — e.g. a HIGH pctile on d_fg_pct means
opponents shoot BETTER against this defender (bad defense); a HIGH pctile
on pct_plusminus means opponents shoot MORE than normal (also bad).

Must run AFTER transform_tracking_defense.py (writes the league file we
read) and after transform.py (writes the hawksData file we enrich).
"""

import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from pipeline.config import SEASON, HAWKS_DATA_FILENAME

HAWKS_DATA   = Path("app/public") / HAWKS_DATA_FILENAME
LEAGUE_FILE  = Path("app/public") / f"league_defense_tracking-{SEASON}.json"
PER_TEAM_DIR = Path("app/public") / "defense_tracking"

MIN_GP = 10  # Dec 2 2026: bumped from 5 (now 20+ games into season; matches hustle)

# Fields we percentile. Each becomes a {value, pctile} entry under
# player.defense_tracking.
FIELDS = ["d_fgm", "d_fga", "d_fg_pct", "normal_fg_pct", "pct_plusminus"]


def compute_percentile(value, pool: list) -> float | None:
    """Fraction of pool strictly below value. None if either is missing."""
    valid = [v for v in pool if v is not None]
    if not valid or value is None:
        return None
    below = sum(1 for v in valid if v < value)
    return round(below / len(valid), 4)


def build_block(defense: dict, pool_by_field: dict) -> dict:
    """Build the defense_tracking {value, pctile} block for one player.

    Matches the Hawks merge behavior below: percentile always computed
    against the pool, regardless of this player's own GP. The pool itself
    only includes MIN_GP qualifiers, so percentiles are stable.
    """
    block = {}
    for field in FIELDS:
        value = defense.get(field)
        pctile = compute_percentile(value, pool_by_field[field])
        block[field] = {"value": value, "pctile": pctile}
    return block


def write_per_team_files(all_players: list[dict], pool_by_field: dict) -> None:
    """Group all league players by team_id and write one file per team.

    Phase 1 of the league-wide pivot (Dec 2 2026). These files back the
    league-wide defense tracking views Phase 2 will wire into the frontend.
    Same pattern as app/public/hustle/<team_id>-<SEASON>.json.
    """
    PER_TEAM_DIR.mkdir(parents=True, exist_ok=True)
    by_team = defaultdict(list)
    team_abbr_by_id = {}

    for lp in all_players:
        team_id = lp.get("team_id")
        # Skip free agents / unassigned (team_id = 0 or missing)
        if not team_id:
            continue
        team_abbr_by_id.setdefault(team_id, lp.get("team"))
        defense = lp.get("defense", {})
        by_team[team_id].append({
            "id":   lp.get("id"),
            "name": lp.get("name"),
            "pos":  lp.get("position"),
            "gp":   lp.get("gp"),
            "mpg":  lp.get("mpg"),
            "defense_tracking": build_block(defense, pool_by_field),
        })

    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for team_id, players_list in by_team.items():
        # Sort by GP desc (established players first), then name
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
    print(f"[hawks-defense-tracking] wrote {len(by_team)} per-team files ({total_players} players) to {PER_TEAM_DIR}")


def run():
    if not LEAGUE_FILE.exists():
        raise FileNotFoundError(
            f"{LEAGUE_FILE} missing — run transform_tracking_defense.py first"
        )

    league = json.loads(LEAGUE_FILE.read_text())
    all_players = league.get("players", [])

    # Build percentile pool: players with enough GP to matter
    pool = [p for p in all_players if (p.get("gp") or 0) >= MIN_GP]
    print(f"[hawks-defense-tracking] percentile pool: {len(pool)} players with GP >= {MIN_GP}")

    # Pre-build each stat's pool values once (vs re-looping per player)
    pool_by_field = {
        field: [p.get("defense", {}).get(field) for p in pool]
        for field in FIELDS
    }

    # Index all league players by id for O(1) Hawks lookup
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
        defense = league_player.get("defense", {})
        player["defense_tracking"] = build_block(defense, pool_by_field)
        updated += 1

    HAWKS_DATA.write_text(json.dumps(hawks, indent=2))
    print(f"[hawks-defense-tracking] updated {updated} Hawks players ({missing} missing from league file)")

    # ---- Phase 1 (Dec 2 2026): write per-team files for all 30 teams ----
    write_per_team_files(all_players, pool_by_field)


if __name__ == "__main__":
    run()
