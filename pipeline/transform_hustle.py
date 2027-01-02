"""
Compute hustle stats + percentiles for all league players.

Reads: data/raw/<SEASON>/league_hustle_<date>.json (latest)
Writes:
  - app/public/hawksData.json (adds player.hustle nested object for Hawks — unchanged behavior)
  - app/public/hustle/<team_id>-<SEASON>.json (NEW Dec 2 2026): per-team files
    for all 30 teams. Phase 1 of the league-wide pivot. See
    claude/league-wide-pivot-plan.md.

Must run AFTER transform.py (writes hawksData.json) and fetch_hustle.py.
"""

import argparse
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from pipeline.config import SEASON, HAWKS_DATA_FILENAME, assert_raw_season_matches

HAWKS_DATA = Path("app/public") / HAWKS_DATA_FILENAME
PER_TEAM_DIR = Path("app/public") / "hustle"
RAW_DIR = Path("data/raw") / SEASON

MIN_GP = 10  # Dec 2 2026: bumped from 5 (now 20+ games into season)

# 11 hustle stats we track, mapped from NBA.com column → our JSON key
HUSTLE_FIELDS = {
    "CONTESTED_SHOTS":      "contested_shots",
    "CONTESTED_SHOTS_2PT":  "contested_shots_2pt",
    "CONTESTED_SHOTS_3PT":  "contested_shots_3pt",
    "DEFLECTIONS":          "deflections",
    "CHARGES_DRAWN":        "charges_drawn",
    "SCREEN_ASSISTS":       "screen_assists",
    "SCREEN_AST_PTS":       "screen_ast_pts",
    "LOOSE_BALLS_RECOVERED": "loose_balls_recovered",
    "BOX_OUTS":             "box_outs",
    "PCT_BOX_OUTS_OFF":     "pct_box_outs_off",
    "PCT_BOX_OUTS_DEF":     "pct_box_outs_def",
}


def latest_file(pattern: str, season: str = SEASON) -> Path | None:
    raw_dir = Path("data/raw") / season
    files = sorted(raw_dir.glob(pattern))
    return files[-1] if files else None


def load_rows(season: str = SEASON) -> tuple[list[dict], list[str]]:
    """Load latest league hustle file. Return (rows as dicts, headers)."""
    hustle_file = latest_file("league_hustle_*.json", season=season)
    if hustle_file is None:
        raise FileNotFoundError("No league_hustle_*.json in data/raw — run fetch_hustle.py first")
    data = json.loads(hustle_file.read_text())
    # Nov 20 (#12 hardening): catch a stale raw file before we overwrite
    # hawksData enrichment with wrong-season numbers.
    assert_raw_season_matches(data, str(hustle_file), expected_season=season)
    rs = data["resultSets"][0]
    headers = rs["headers"]
    # Convert each row (a flat list) into a dict for easy field access
    rows = [dict(zip(headers, row)) for row in rs["rowSet"]]
    return rows, headers


def compute_percentile(value, pool: list) -> float | None:
    """Fraction of pool strictly below value. Returns None if either is missing."""
    valid = [v for v in pool if v is not None]
    if not valid or value is None:
        return None
    below = sum(1 for v in valid if v < value)
    return round(below / len(valid), 4)


def build_hustle_block(row: dict, pool_by_stat: dict) -> dict:
    """Build the 11-field hustle block for one player.

    Matches the behavior of the Hawks merge below: percentile is always
    computed against the pool regardless of this player's own GP. The
    pool itself only includes MIN_GP qualifiers, so percentiles are
    stable against a stable baseline.
    """
    block = {}
    for nba_key, our_key in HUSTLE_FIELDS.items():
        value = row.get(nba_key)
        pctile = compute_percentile(value, pool_by_stat[nba_key])
        block[our_key] = {"value": value, "pctile": pctile}
    return block


def write_per_team_files(rows: list[dict], gp_key: str, pool_by_stat: dict, season: str = SEASON) -> None:
    """Group all league players by team and write one file per team.

    Phase 1 of the league-wide pivot (Dec 2 2026). These files back the
    league-wide hustle views Phase 2 will wire into the frontend.

    File shape:
      {
        "season": "2026-27",
        "team_id": 1610612737,
        "team_abbr": "ATL",
        "generated_at": "2026-12-02T19:25:00Z",
        "min_gp": 10,
        "players": [
          { "id": ..., "name": ..., "gp": ..., "mpg": ...,
            "hustle": { ... 11 stats ... },
            "stl_p75": null, "deflections_p75": null },
          ...
        ]
      }

    On the two null fields: computing per-75-possessions requires per-player
    pace + mpg, which only hawksData has for Hawks players today. Left as
    null in per-team files for now (see pivot plan Phase 1 design call #3).
    Phase 2 can backfill using team-average pace as a proxy if a widget
    needs them.
    """
    PER_TEAM_DIR.mkdir(parents=True, exist_ok=True)
    by_team = defaultdict(list)
    team_abbr_by_id = {}

    for row in rows:
        team_id = row.get("TEAM_ID")
        # Skip free agents / unassigned (TEAM_ID = 0 or missing)
        if not team_id:
            continue
        team_abbr_by_id.setdefault(team_id, row.get("TEAM_ABBREVIATION"))
        by_team[team_id].append({
            "id": row.get("PLAYER_ID"),
            "name": row.get("PLAYER_NAME"),
            "gp": row.get(gp_key),
            "mpg": row.get("MIN"),
            "hustle": build_hustle_block(row, pool_by_stat),
            "stl_p75": None,          # per-75 note in docstring above
            "deflections_p75": None,
        })

    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for team_id, players_list in by_team.items():
        # Sort by games played desc (most established first), then name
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
    print(f"[hustle] wrote {len(by_team)} per-team files ({total_players} players) to {PER_TEAM_DIR}")


def run(season: str = SEASON):
    hawks_data_path = Path("app/public") / f"hawksData-{season}.json"
    rows, headers = load_rows(season=season)
    print(f"[hustle] loaded {len(rows)} players from latest league hustle file")

    # NBA endpoints use G or GP depending on which one — detect which
    gp_key = "G" if "G" in headers else "GP"

    # Qualifying league pool for percentile baseline
    pool_rows = [r for r in rows if (r.get(gp_key) or 0) >= MIN_GP]
    print(f"[hustle] percentile pool: {len(pool_rows)} players with {gp_key} >= {MIN_GP}")

    # Pre-extract each stat's full pool once (vs re-looping per Hawks player)
    pool_by_stat = {
        nba_key: [r.get(nba_key) for r in pool_rows]
        for nba_key in HUSTLE_FIELDS
    }

    # Index all rows by PLAYER_ID for O(1) Hawks lookup
    by_pid = {r["PLAYER_ID"]: r for r in rows}

    # ---- Hawks merge (unchanged behavior, still writes hawksData.json) ----
    hawks = json.loads(hawks_data_path.read_text())
    players = hawks.get("players", [])

    updated = 0
    missing = 0
    for player in players:
        row = by_pid.get(player["id"])
        if row is None:
            missing += 1
            continue
        hustle = {}
        for nba_key, our_key in HUSTLE_FIELDS.items():
            value = row.get(nba_key)
            pctile = compute_percentile(value, pool_by_stat[nba_key])
            hustle[our_key] = {"value": value, "pctile": pctile}
        player["hustle"] = hustle

        # Per-75-possessions normalization. Standard analytics convention
        # (The F5, Thinking Basketball, etc.) is to normalize counting
        # stats by estimated possessions on the floor rather than minutes,
        # because pace varies by team and lineup.
        #
        # Approximation: possessions_on_floor_per_game ≈ pace * mpg / 48,
        # where pace is team pace (poss per 48) from the advanced measure.
        # So: stat_per_75 = stat_per_game * 75 / (pace * mpg / 48)
        #                 = stat_per_game * 3600 / (pace * mpg)
        #
        # We ship these fields flat so Charts/Compare pages can read them
        # directly without any extra computation.
        pace = player.get("pace")
        mpg = player.get("mpg")
        if pace and mpg:
            denom = pace * mpg
            spg = player.get("spg")
            deflections = player.get("deflections")
            player["stl_p75"] = (spg * 3600 / denom) if spg is not None else None
            player["deflections_p75"] = (
                deflections * 3600 / denom if deflections is not None else None
            )
        else:
            player["stl_p75"] = None
            player["deflections_p75"] = None

        updated += 1

    hawks_data_path.write_text(json.dumps(hawks, indent=2))
    print(f"[hustle] updated {updated} Hawks players ({missing} missing from league file)")

    # ---- Phase 1 (Dec 2 2026): write per-team files for all 30 teams ----
    write_per_team_files(rows, gp_key, pool_by_stat, season=season)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Transform hustle stats for a season.")
    parser.add_argument(
        "--season",
        default=SEASON,
        metavar="YYYY-YY",
        help=f"Season to transform (default: {SEASON} from pipeline.config).",
    )
    args = parser.parse_args()
    run(season=args.season)
