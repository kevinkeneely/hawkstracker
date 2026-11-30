"""
Fetch the current roster for every NBA team (30 calls per run).

#32 Session 1 (Nov 30, 2026) — part of the league-wide injury + roster +
opponent projection infrastructure. See `claude/post-launch-followups.md` #32.

Why this exists: the hawksData.json pipeline covers the Hawks roster, but to
project opponent player stats we need to know which players are currently on
every other team. NBA.com's CommonTeamRoster endpoint returns that per team.

Idempotent + hash-gated writes: NBA rosters change rarely (trades, 10-day
contracts, two-way conversions). We fetch daily to stay current, but hash
each team's roster shape and only rewrite the raw file when it actually
changes vs the prior cached file. Keeps the daily cron's commit log clean
on no-change days.

Output:
    data/raw/<SEASON>/rosters/<team_id>.json   — raw CommonTeamRoster response per team
    (+ a sibling .hash file for the idempotence check)

Downstream consumer: pipeline.transform_team_rosters produces
app/public/team_rosters-<SEASON>.json for the frontend.

Runtime: ~30 API calls × ~1s = ~60 seconds added to the daily cron.
The hash check makes subsequent runs effectively free when nothing changed.
"""

import hashlib
import json
import time
from pathlib import Path

from pipeline import config  # noqa: F401 — triggers NBA.com header override
from nba_api.stats.endpoints import commonteamroster

from pipeline.config import SEASON, RAW_DATA_DIR
from pipeline.fetch import fetch_with_retries, TIMEOUT

RATE_LIMIT_SLEEP = 1.0

OUT_DIR = Path(RAW_DATA_DIR) / SEASON / 'rosters'

# Loaded once at run() start from app/public/league_team_stats-<SEASON>.json
# since we need the full set of 30 team_ids and the file is already published.
LEAGUE_STATS_PATH = Path(f'app/public/league_team_stats-{SEASON}.json')


def _team_ids():
    """Read the 30 team_ids from league_team_stats-<SEASON>.json."""
    if not LEAGUE_STATS_PATH.exists():
        raise RuntimeError(
            f'{LEAGUE_STATS_PATH} missing — fetch_league_team_stats must run '
            f'before fetch_team_rosters'
        )
    data = json.loads(LEAGUE_STATS_PATH.read_text())
    return [(t['id'], t.get('name', str(t['id'])), t.get('tricode', '?'))
            for t in data.get('teams', [])]


def _fetch_roster(team_id):
    """Fetch one team's current roster."""
    return fetch_with_retries(
        commonteamroster.CommonTeamRoster,
        team_id=team_id,
        season=SEASON,
        timeout=TIMEOUT,
    ).get_dict()


def _roster_hash(data):
    """Stable hash of the roster shape — sorted (player_id, position) pairs.
    We don't care if NBA.com reshuffles row order or adds non-roster metadata;
    we care if the SET of (pid, pos) pairs changed. Any meaningful change (new
    signing, trade, waiver, position reassignment) flips the hash."""
    result_sets = data.get('resultSets', [])
    if not result_sets:
        return 'empty'
    rs = result_sets[0]  # "CommonTeamRoster" is first
    headers = rs.get('headers', [])
    try:
        pid_idx = headers.index('PLAYER_ID')
        pos_idx = headers.index('POSITION')
    except ValueError:
        return 'bad_headers'
    pairs = sorted(
        (str(row[pid_idx]), str(row[pos_idx] or ''))
        for row in rs.get('rowSet', [])
    )
    return hashlib.sha256(json.dumps(pairs).encode()).hexdigest()


def run():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    teams = _team_ids()
    print(f'[team-rosters] fetching rosters for {len(teams)} teams')

    changed = 0
    skipped = 0
    failed = []
    for i, (team_id, team_name, tricode) in enumerate(teams):
        try:
            data = _fetch_roster(team_id)
            new_hash = _roster_hash(data)
            hash_path = OUT_DIR / f'{team_id}.hash'
            data_path = OUT_DIR / f'{team_id}.json'
            prior_hash = hash_path.read_text().strip() if hash_path.exists() else None
            if prior_hash == new_hash and data_path.exists():
                skipped += 1
                print(f'  → {tricode} ({team_id}): unchanged')
            else:
                data_path.write_text(json.dumps(data))
                hash_path.write_text(new_hash)
                changed += 1
                print(f'  → {tricode} ({team_id}): {"updated" if prior_hash else "new"}')
        except Exception as e:
            print(f'  → {tricode} ({team_id}): FAILED — {e}')
            failed.append(tricode)
        # Rate-limit between NBA.com calls
        if i < len(teams) - 1:
            time.sleep(RATE_LIMIT_SLEEP)

    print(f'[team-rosters] done — {changed} changed, {skipped} unchanged, '
          f'{len(failed)} failed' +
          (f' ({", ".join(failed)})' if failed else ''))


if __name__ == '__main__':
    run()
