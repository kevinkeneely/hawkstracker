"""
Merge data/manual_injuries.json into app/public/injuries-<SEASON>.json.

Why this exists: the NBA's official injury report only lists players whose
team's next game is within ~24 hours. If a player has been Out for weeks but
their team doesn't play today, they won't be on the current report — so the
pipeline sees an "empty" roster of injuries and the projections dashboard
confidently shows them with full projected stats. Manual overrides fill that
gap.

Merge rules:
  - Official NBA report wins on conflict. If the report lists player X as
    Available (or any status at all), the manual entry for X is ignored.
    This means manual entries auto-expire the moment the NBA posts fresher
    info — no bookkeeping needed.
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

    if not OFFICIAL_PATH.exists():
        print(f'[merge-manual-injuries] WARNING: {OFFICIAL_PATH} missing — '
              f'run pipeline.fetch_injury_report first', file=sys.stderr)
        return

    payload = json.loads(OFFICIAL_PATH.read_text())
    players = payload.get('players', {}) or {}

    added = []
    skipped_conflict = []
    for pid, entry in manual.items():
        if pid in players:
            # Official report wins on conflict — manual entry ignored.
            skipped_conflict.append(entry.get('name', pid))
            continue
        players[pid] = _strip_manual_fields(entry)
        added.append(entry.get('name', pid))

    payload['players'] = players
    # Mark the file so downstream consumers know it's a merge, not a pure
    # NBA snapshot. Non-breaking additional field.
    payload['manual_overrides_applied'] = added
    payload['merged_at'] = datetime.datetime.now().astimezone().isoformat(timespec='seconds')

    OFFICIAL_PATH.write_text(json.dumps(payload, indent=2))
    # Rewrite today's dated snapshot so the historical record matches the
    # merged file (not the unmerged one fetch_injury_report wrote earlier).
    SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_PATH.write_text(json.dumps(payload, indent=2))

    print(f'[merge-manual-injuries] added {len(added)} manual overrides: {", ".join(added)}')
    if skipped_conflict:
        print(f'[merge-manual-injuries] official report already listed, skipping manual: '
              f'{", ".join(skipped_conflict)}')


if __name__ == '__main__':
    run()
