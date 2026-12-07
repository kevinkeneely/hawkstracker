"""
Merge data/manual_injuries.json into app/public/injuries-<SEASON>.json.

Why this exists: the NBA's official injury report only lists players whose
team's next game is within ~24 hours. If a player has been Out for weeks but
their team doesn't play today, they won't be on the current report — so the
pipeline sees an "empty" roster of injuries and the projections dashboard
confidently shows them with full projected stats. Manual overrides fill that
gap.

Merge rules:
  - Official NBA report wins on conflict, scoped per-team. If the report
    lists team X's roster at all (team_id appears in `by_team`), ALL manual
    entries for team X are ignored — the NBA's filing is considered the
    authoritative word for that team for that day. This means manual entries
    auto-expire the moment the NBA posts fresher info for their team.
    Manual entries for teams NOT in today's report are kept and merged in.
  - Each manual entry carries a `team_id` field (#32 Session 1 schema);
    merged output writes to both `players` (flat map) and `by_team` (per-team
    index), matching fetch_injury_report.py's dual-shape output.
  - Manual entries with an `until` date (YYYY-MM-DD) are dropped when
    today's date > until. Provides a safety net against stale entries
    Kevin forgets to clean up.
  - This script also rewrites today's dated snapshot under
    injuries_history/<season>/<date>.json so the historical record
    reflects what we actually knew that day, not just what the NBA
    chose to file.

Run manually with:
    python3 -m pipeline.merge_manual_injuries

Wired into scripts/daily-refresh.sh immediately after fetch_injury_report.
"""

import datetime
import json
import sys
from pathlib import Path

from pipeline.config import SEASON

MANUAL_PATH = Path('data/manual_injuries.json')
OFFICIAL_PATH = Path(f'app/public/injuries-{SEASON}.json')
SNAPSHOT_PATH = Path(f'app/public/injuries_history/{SEASON}/{datetime.date.today().isoformat()}.json')


def _load_manual():
    if not MANUAL_PATH.exists():
        print(f'[merge-manual-injuries] no {MANUAL_PATH} — nothing to merge')
        return {}
    try:
        data = json.loads(MANUAL_PATH.read_text())
    except json.JSONDecodeError as e:
        print(f'[merge-manual-injuries] WARNING: {MANUAL_PATH} is not valid JSON: {e}',
              file=sys.stderr)
        return {}
    season = data.get('season')
    if season and season != SEASON:
        print(f'[merge-manual-injuries] {MANUAL_PATH} is for {season}, not {SEASON} — skipping')
        return {}
    return data.get('players', {}) or {}


def _drop_expired(manual):
    today = datetime.date.today().isoformat()
    kept = {}
    dropped = []
    for pid, entry in manual.items():
        until = entry.get('until')
        if until and until < today:
            dropped.append(f"{entry.get('name', pid)} (until {until})")
            continue
        kept[pid] = entry
    if dropped:
        print(f'[merge-manual-injuries] expired entries dropped: {", ".join(dropped)}')
    return kept


def _drop_if_recently_played(manual, days=3):
    """Drop manual-Out entries for players who have appeared in a game within
    the last N days — the player is clearly active, the override is stale.

    Reads per-player game log files (app/public/player_game_logs/<pid>-<SEASON>.json)
    written by transform_player_game_logs. Looks at the max game date for each
    manual-override player; if the latest game is within `days` days of today,
    skips the override and logs a warning so Kevin can clean up the manual entry
    at his leisure. Does NOT modify data/manual_injuries.json itself — that's
    the user's file; the guard is runtime-only.

    Why this exists: the `until` date handles "player is out for N weeks" cleanup,
    but not "player recovered faster than expected and is back in the lineup."
    Dec 7 2026 example: Jock Landale was added as Out on Nov 30 with until=Dec 15,
    but played Dec 4 — the manual override was silently stripping him from
    projections for days after he returned.
    """
    from datetime import date, timedelta
    today = date.today()
    cutoff = today - timedelta(days=days)
    GAME_LOG_DIR = Path('app/public/player_game_logs')
    kept = {}
    dropped = []
    for pid, entry in manual.items():
        glpath = GAME_LOG_DIR / f'{pid}-{SEASON}.json'
        if not glpath.exists():
            # No game log — can't verify activity. Keep the override (safer to
            # trust Kevin's manual entry than to drop it on missing data).
            kept[pid] = entry
            continue
        try:
            gl = json.loads(glpath.read_text())
        except json.JSONDecodeError:
            kept[pid] = entry
            continue
        games = gl.get('games', [])
        if not games:
            kept[pid] = entry
            continue
        # Game dates are YYYY-MM-DD strings; max() string-compare works.
        latest_date_str = max(g.get('date', '') for g in games)
        try:
            latest_date = date.fromisoformat(latest_date_str)
        except ValueError:
            kept[pid] = entry
            continue
        if latest_date >= cutoff:
            dropped.append(f"{entry.get('name', pid)} (played {latest_date_str}, within {days}d)")
            continue
        kept[pid] = entry
    if dropped:
        print(f'[merge-manual-injuries] auto-guard dropped (player is active): '
              f'{", ".join(dropped)} — consider removing these entries from '
              f'{MANUAL_PATH}')
    return kept


def _strip_manual_fields(entry):
    """Match the shape produced by fetch_injury_report.match_players.
    The manual file carries extras (name, until) for human-readability;
    the merged output only needs the official fields."""
    return {
        'status': entry.get('status', 'Out'),
        'reason': entry.get('reason', ''),
    }


def run():
    manual = _load_manual()
    if not manual:
        print('[merge-manual-injuries] no manual entries to merge')
        return

    manual = _drop_expired(manual)
    if not manual:
        print('[merge-manual-injuries] all manual entries expired')
        return

    manual = _drop_if_recently_played(manual)
    if not manual:
        print('[merge-manual-injuries] all manual entries dropped by recent-play guard')
        return

    if not OFFICIAL_PATH.exists():
        print(f'[merge-manual-injuries] WARNING: {OFFICIAL_PATH} missing — '
              f'run pipeline.fetch_injury_report first', file=sys.stderr)
        return

    payload = json.loads(OFFICIAL_PATH.read_text())
    players = payload.get('players', {}) or {}
    by_team = payload.get('by_team', {}) or {}

    # Per-team conflict scope: if a team already appears in the official
    # report's by_team index, the NBA has filed for that team today and we
    # defer to their filing entirely. Manual entries for OTHER teams are
    # merged in. Skipping per-team rather than per-player avoids the edge
    # case where our manual entry contradicts an official "Available" that
    # the NBA posted an hour ago.
    teams_in_official = set(by_team.keys())

    added = []
    skipped_conflict = []
    for pid, entry in manual.items():
        team_id = entry.get('team_id')
        if not team_id:
            print(f'[merge-manual-injuries] WARNING: manual entry {pid} missing '
                  f'team_id — skipping', file=sys.stderr)
            continue
        team_id_str = str(team_id)
        if team_id_str in teams_in_official:
            skipped_conflict.append(f"{entry.get('name', pid)} "
                                    f"(team {team_id_str} already in official)")
            continue
        stripped = _strip_manual_fields(entry)
        # Write both shapes: flat players (with team_id) and nested by_team.
        players[pid] = {'team_id': team_id, **stripped}
        by_team.setdefault(team_id_str, {})[pid] = stripped
        added.append(entry.get('name', pid))

    payload['players'] = players
    payload['by_team'] = by_team
    # Mark the file so downstream consumers know it's a merge, not a pure
    # NBA snapshot. Non-breaking additional fields.
    payload['manual_overrides_applied'] = added
    payload['merged_at'] = datetime.datetime.now().astimezone().isoformat(timespec='seconds')

    OFFICIAL_PATH.write_text(json.dumps(payload, indent=2))
    # Rewrite today's dated snapshot so the historical record matches the
    # merged file (not the unmerged one fetch_injury_report wrote earlier).
    SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_PATH.write_text(json.dumps(payload, indent=2))

    print(f'[merge-manual-injuries] added {len(added)} manual overrides: {", ".join(added)}')
    if skipped_conflict:
        print(f'[merge-manual-injuries] skipping (team already in official report): '
              f'{", ".join(skipped_conflict)}')


if __name__ == '__main__':
    run()
