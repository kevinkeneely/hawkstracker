"""
Backfill shots for mid-season-traded players.

The daily fetch_shots.py fetches shots per player keyed to their CURRENT
team. Mid-season-traded players lose their old-team shots. This script
rounds those up.

For each season passed on the CLI:
 1. Scan app/public/player_game_logs/*-<season>.json for players whose
    game log shows multiple team_tricodes.
 2. For each such player, determine which team_id(s) are missing from
    their current app/public/shots/<pid>-<season>.json file.
 3. Fetch shotchartdetail per missing (player, team_id) pair.
 4. Append the trimmed shots to both app/public/shots and data/shots
    files (same format transform_shots.py writes).
 5. Re-run transform_shot_zones.py for the season to update zones in
    hawksData + league_leaderboards.

Idempotent: shots are keyed by (game_id, x, y, made, type) and dedup'd
before writing, so running twice doesn't duplicate.
"""

import json
import sys
import time
from collections import defaultdict
from pathlib import Path

from pipeline import config  # noqa: F401 — header override
from nba_api.stats.endpoints import shotchartdetail
from pipeline.fetch import fetch_with_retries, TIMEOUT

RATE_LIMIT = 1.5

# Maps NBA tricode → team_id (same list as pipeline uses elsewhere)
TRICODE_TO_TEAM_ID = {
    'ATL': 1610612737, 'BOS': 1610612738, 'CLE': 1610612739, 'NOP': 1610612740,
    'CHI': 1610612741, 'DAL': 1610612742, 'DEN': 1610612743, 'GSW': 1610612744,
    'HOU': 1610612745, 'LAC': 1610612746, 'LAL': 1610612747, 'MIA': 1610612748,
    'MIL': 1610612749, 'MIN': 1610612750, 'BKN': 1610612751, 'NYK': 1610612752,
    'ORL': 1610612753, 'IND': 1610612754, 'PHI': 1610612755, 'PHX': 1610612756,
    'POR': 1610612757, 'SAC': 1610612758, 'SAS': 1610612759, 'OKC': 1610612760,
    'TOR': 1610612761, 'UTA': 1610612762, 'MEM': 1610612763, 'WAS': 1610612764,
    'DET': 1610612765, 'CHA': 1610612766,
}

FIELDS = {
    "LOC_X": "x", "LOC_Y": "y", "SHOT_MADE_FLAG": "made",
    "SHOT_TYPE": "type", "SHOT_DISTANCE": "dist", "SHOT_ZONE_BASIC": "zone",
    "GAME_ID": "game_id",
}


def _fetch_shots(player_id, team_id, season):
    result = fetch_with_retries(
        shotchartdetail.ShotChartDetail,
        team_id=team_id, player_id=player_id, season_nullable=season,
        season_type_all_star="Regular Season",
        context_measure_simple="FGA", timeout=TIMEOUT,
    )
    raw = json.loads(result.get_json())
    config.assert_raw_season_matches(
        raw,
        f"ShotChartDetail player={player_id} season={season}",
        expected_season=season,
    )
    rs = raw["resultSets"][0]
    headers = rs["headers"]
    idx = {col: headers.index(col) for col in FIELDS if col in headers}
    out = []
    for row in rs["rowSet"]:
        out.append({v: row[idx[k]] for k, v in FIELDS.items() if k in idx})
    return out


def _dedup_shots(shots):
    seen = set()
    out = []
    for s in shots:
        # Dedup key: game_id + coords + made/missed is enough to spot a dup
        k = (s.get('game_id'), s.get('x'), s.get('y'), s.get('made'), s.get('type'))
        if k in seen:
            continue
        seen.add(k)
        out.append(s)
    return out


def backfill_season(season):
    print(f"\n=== Backfill {season} ===")
    gl_dir = Path("app/public/player_game_logs")
    shots_pub = Path("app/public/shots")
    shots_data = Path("data/shots")
    shots_pub.mkdir(parents=True, exist_ok=True)
    shots_data.mkdir(parents=True, exist_ok=True)

    # Step 1: Find traded players and their team_tricodes (ordered by game date)
    traded = {}  # pid -> {tricode -> team_id}
    for gl_file in gl_dir.glob(f"*-{season}.json"):
        try:
            d = json.loads(gl_file.read_text())
            games = d.get('games', [])
            tricodes = {g.get('team_tricode') for g in games if g.get('team_tricode')}
            if len(tricodes) > 1:
                pid = d.get('player_id') or int(gl_file.stem.split('-')[0])
                teams = {tc: TRICODE_TO_TEAM_ID[tc] for tc in tricodes if tc in TRICODE_TO_TEAM_ID}
                if teams:
                    traded[pid] = (d.get('player_name') or str(pid), teams)
        except Exception as e:
            print(f"  [warn] {gl_file.name}: {e}")
    print(f"Found {len(traded)} traded players")

    # Step 2+3: For each traded player, fetch missing team shots
    processed = 0
    for pid, (name, teams) in traded.items():
        shots_file = shots_pub / f"{pid}-{season}.json"
        if shots_file.exists():
            existing = json.loads(shots_file.read_text())
        else:
            existing = []
        existing_game_ids = {s.get('game_id') for s in existing if s.get('game_id')}

        # Determine which teams are "missing" — teams the player played on
        # whose games aren't represented in the existing shot file.
        missing_teams = []
        for tc, tid in teams.items():
            # Find a game_id from this team in the game log; if that
            # game_id isn't in existing shots, this team is missing.
            try:
                gl = json.loads((gl_dir / f"{pid}-{season}.json").read_text())
                team_game_ids = {g['game_id'] for g in gl['games'] if g.get('team_tricode') == tc}
                if not (team_game_ids & existing_game_ids):
                    missing_teams.append((tc, tid))
            except Exception:
                missing_teams.append((tc, tid))

        if not missing_teams:
            continue

        print(f"  {name} ({pid}): missing teams {[tc for tc,_ in missing_teams]} (existing shots: {len(existing)})")
        all_new = []
        for tc, tid in missing_teams:
            try:
                new = _fetch_shots(pid, tid, season)
                print(f"    {tc}: +{len(new)} shots")
                all_new.extend(new)
                time.sleep(RATE_LIMIT)
            except Exception as e:
                print(f"    {tc}: FAILED {e}")

        if all_new:
            combined = _dedup_shots(existing + all_new)
            shots_file.write_text(json.dumps(combined))
            (shots_data / f"{pid}-{season}.json").write_text(json.dumps(combined))
            processed += 1

    print(f"Updated {processed} players' shot files for {season}")


if __name__ == "__main__":
    seasons = sys.argv[1:] or [config.SEASON]
    for s in seasons:
        backfill_season(s)
