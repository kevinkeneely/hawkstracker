"""
Transform the 30 per-team raw CommonTeamRoster responses into one unified
app/public/team_rosters-<SEASON>.json keyed by team_id.

#32 Session 1 (Nov 30, 2026). See `claude/post-launch-followups.md` #32.

Output shape:
    {
      "season": "2026-27",
      "generated_at": "...",
      "teams": {
        "1610612737": {
          "tricode": "ATL",
          "name": "Atlanta Hawks",
          "players": [
            {"player_id": 1630700, "name": "Dyson Daniels", "position": "G", "number": "5"},
            ...
          ]
        },
        ...
      }
    }

Position is kept as NBA.com's raw value (e.g. "G", "F", "C", "G-F", "F-C");
downstream consumers can take the first letter via the existing
positionBucket() helper in app/src/lib/playerProjections.js.

Includes a one-shot DIAGNOSTIC at the end: prints first-letter position
bucket counts for NYK / OKC / DEN against reasonable reference counts so we
can sanity-check that CommonTeamRoster's POSITION field is reliable enough
for Phase-3-style same-position weighting on opp teams (#32 Q3 decision).
If the counts look weird, we pause before Session 2 and look for a richer
position source.
"""

import datetime
import json
from datetime import datetime as _dt
from pathlib import Path

from pipeline.config import SEASON, RAW_DATA_DIR

# Default paths for the current season (SEASON auto-computes from today's
# date in config.py). Callers that need a different season pass it to run().
RAW_DIR = Path(RAW_DATA_DIR) / SEASON / 'rosters'
OUT_PATH = Path(f'app/public/team_rosters-{SEASON}.json')
LEAGUE_STATS_PATH = Path(f'app/public/league_team_stats-{SEASON}.json')


def _paths_for(season: str):
    """Return (RAW_DIR, OUT_PATH, LEAGUE_STATS_PATH) for an arbitrary season."""
    return (
        Path(RAW_DATA_DIR) / season / 'rosters',
        Path(f'app/public/team_rosters-{season}.json'),
        Path(f'app/public/league_team_stats-{season}.json'),
    )


def _parse_birthdate(raw):
    """NBA.com's CommonTeamRoster returns birthdates as 'APR 19, 1999'.
    Convert to ISO 'YYYY-MM-DD' so downstream code doesn't have to parse.
    Returns None if the raw value is missing or unparseable."""
    if not raw:
        return None
    try:
        return _dt.strptime(raw.strip(), '%b %d, %Y').strftime('%Y-%m-%d')
    except (ValueError, AttributeError):
        return None


def _slim_roster(raw):
    """Convert one raw CommonTeamRoster response to a slim list of
    {player_id, name, position, number, birthdate, height, weight}.

    Dec 28, 2026: added birthdate/height/weight pass-through so the HIM
    metric pipeline can compute age (and age^2) per player-game without
    an extra CommonPlayerInfo fetch — the raw CommonTeamRoster response
    already carries these fields, this transform just wasn't keeping
    them in the slimmed output."""
    result_sets = raw.get('resultSets', [])
    if not result_sets:
        return []
    rs = result_sets[0]  # "CommonTeamRoster"
    headers = rs.get('headers', [])
    try:
        pid_idx    = headers.index('PLAYER_ID')
        name_idx   = headers.index('PLAYER')
        pos_idx    = headers.index('POSITION')
        num_idx    = headers.index('NUM')
        birth_idx  = headers.index('BIRTH_DATE')
        height_idx = headers.index('HEIGHT')
        weight_idx = headers.index('WEIGHT')
    except ValueError as e:
        print(f'  [warn] roster shape unexpected: {e}')
        return []
    players = []
    for row in rs.get('rowSet', []):
        players.append({
            'player_id': row[pid_idx],
            'name': row[name_idx],
            'position': row[pos_idx] or '',
            'number': row[num_idx] or '',
            'birthdate': _parse_birthdate(row[birth_idx]),  # ISO YYYY-MM-DD, None if missing
            'height': row[height_idx] or '',                 # NBA-style "6-4"
            'weight': row[weight_idx] or '',                 # NBA-style "220" (lbs, string)
        })
    return players


def _team_meta(league_stats_path: Path = LEAGUE_STATS_PATH):
    """Load tricode + display name for each team from league_team_stats."""
    data = json.loads(league_stats_path.read_text())
    return {str(t['id']): {'tricode': t.get('tricode', '?'),
                            'name': t.get('name', '?')}
            for t in data.get('teams', [])}


def _diagnostic_position_buckets(teams):
    """#32 Q3 spot check: print first-letter position buckets for NYK / OKC /
    DEN against rough reference counts. If the counts are wildly off, we need
    to re-examine Q3's "trust CommonTeamRoster first-letter" decision before
    Session 2 wires this into projectRoster."""
    print()
    print('=' * 60)
    print('#32 Q3 POSITION SPOT CHECK (does CommonTeamRoster POSITION pass smell test?)')
    print('=' * 60)
    probes = [
        ('1610612752', 'NYK'),
        ('1610612760', 'OKC'),
        ('1610612743', 'DEN'),
    ]
    for team_id, tricode in probes:
        team = teams.get(team_id)
        if not team:
            print(f'  {tricode}: not in output (skipping)')
            continue
        buckets = {'G': 0, 'F': 0, 'C': 0, '?': 0}
        for p in team['players']:
            first = (p['position'] or '?')[0:1].upper()
            if first not in buckets:
                first = '?'
            buckets[first] += 1
        total = sum(buckets.values())
        print(f'  {tricode} ({total} players): G={buckets["G"]}  F={buckets["F"]}  '
              f'C={buckets["C"]}  ?={buckets["?"]}')
        # Also list a few to make the sanity check human-readable
        samples = [(p['name'], p['position']) for p in team['players'][:5]]
        for name, pos in samples:
            print(f'      - {name:30s}  {pos}')
    print()
    print('Reference: healthy NBA rosters of ~15-18 players typically have ')
    print('  G: 4-7  F: 5-9  C: 2-4')
    print('If any team here is way off (e.g. all 15 listed "F"), the source is ')
    print('unreliable and we should revisit Q3 before Session 2.')
    print('=' * 60)


def run(season: str = SEASON):
    raw_dir, out_path, league_stats_path = _paths_for(season)
    meta = _team_meta(league_stats_path)
    teams = {}
    missing = []
    for team_id, info in meta.items():
        raw_path = raw_dir / f'{team_id}.json'
        if not raw_path.exists():
            missing.append(info['tricode'])
            continue
        raw = json.loads(raw_path.read_text())
        teams[team_id] = {
            'tricode': info['tricode'],
            'name': info['name'],
            'players': _slim_roster(raw),
        }

    payload = {
        'season': season,
        'generated_at': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
        'teams': teams,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2))

    total_players = sum(len(t['players']) for t in teams.values())
    print(f'[team-rosters-transform] wrote {out_path}')
    print(f'[team-rosters-transform] {len(teams)} teams, {total_players} players')
    if missing:
        print(f'[team-rosters-transform] WARNING: raw file missing for teams: '
              f'{", ".join(missing)} — run fetch_team_rosters first')

    _diagnostic_position_buckets(teams)


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--season', default=SEASON,
                    help=f'Season to transform (default: {SEASON}). '
                         f'Expects raw data at data/raw/<SEASON>/rosters/ and '
                         f'app/public/league_team_stats-<SEASON>.json to exist.')
    args = ap.parse_args()
    run(season=args.season)
