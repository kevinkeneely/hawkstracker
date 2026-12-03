"""Fetch shotchartdetail per league player and save per-player raw files.

Dec 2 2026 (Phase 1 of the league-wide pivot): expanded from 14 Hawks to
all ~485 league players. See claude/league-wide-pivot-plan.md.

- Player IDs + their current team IDs sourced from the latest league_base_<date>.json
  file. Each API call passes that player's actual TEAM_ID (not the old hardcoded
  ATLANTA_TEAM_ID). Mid-season-traded players: only their current-team shots
  come back; prior-team shots are lost. Phase 2+ refinement can handle trades.
- Idempotent: skips any player whose shots_<pid>_<today>.json already exists
  on disk, so a mid-run crash resumes without re-fetching.
- RATE_LIMIT_SLEEP bumped 1.0 -> 1.5s (same as fetch_player_career; ~485
  calls = ~18 min at 1.5s).

Written to data/raw/<season>/shots_<player_id>_<date>.json for consumption by
transform_shots.py.
"""

import json
import time
from datetime import date
from pathlib import Path

from pipeline import config  # noqa: F401 — triggers NBA.com header override
from nba_api.stats.endpoints import shotchartdetail

from pipeline.config import SEASON, RAW_DATA_DIR
from pipeline.fetch import fetch_with_retries, TIMEOUT

RATE_LIMIT_SLEEP = 1.5  # Dec 2 2026: bumped from 1.0 for league-wide


def _fetch_player_shots(player_id, team_id, season=SEASON):
    """Fetch all regular-season shots for one player on their current team."""
    result = shotchartdetail.ShotChartDetail(
        team_id=team_id,
        player_id=player_id,
        season_nullable=season,
        season_type_all_star="Regular Season",
        context_measure_simple="FGA",  # all field-goal attempts
        timeout=TIMEOUT,
    )
    return result.get_dict()


def _load_league_roster():
    """Return [(player_id, team_id, player_name)] from the latest league_base file.

    TEAM_ID is each player's CURRENT team. For mid-season-traded players this
    is their new team only — prior-team shots won't be captured. Phase 2+
    refinement can split on PLAYER_LAST_TEAM_ID or fetch multiple times.
    """
    raw_dir = Path(RAW_DATA_DIR) / SEASON
    files = sorted(raw_dir.glob("league_base_*.json"))
    if not files:
        raise FileNotFoundError(
            f"No league_base_*.json in {raw_dir} — run fetch_league_base.py first"
        )
    with open(files[-1]) as f:
        data = json.load(f)
    rs = next(r for r in data["resultSets"] if r["name"] == "LeagueDashPlayerStats")
    h = rs["headers"]
    pid_i = h.index("PLAYER_ID")
    tid_i = h.index("TEAM_ID")
    name_i = h.index("PLAYER_NAME")
    return [(row[pid_i], row[tid_i], row[name_i]) for row in rs["rowSet"]]


def run():
    today = date.today().isoformat()
    out_dir = Path(RAW_DATA_DIR) / SEASON
    out_dir.mkdir(parents=True, exist_ok=True)

    roster = _load_league_roster()
    total = len(roster)
    print(f"[shots] fetching shot chart for {total} league players ({SEASON})")
    print(f"[shots] rate limit: {RATE_LIMIT_SLEEP}s between calls; idempotent (skips existing today's files)")

    ok = 0
    skipped = 0
    failed = 0
    for i, (pid, team_id, name) in enumerate(roster, 1):
        out_path = out_dir / f"shots_{pid}_{today}.json"
        if out_path.exists():
            skipped += 1
            continue
        # Guard against bad TEAM_ID (should never be 0 in current league_base,
        # but if NBA.com returns one we skip rather than fail the whole run)
        if not team_id:
            print(f"  [{i:3d}/{total}] {name} ({pid})... SKIPPED (no team_id)")
            failed += 1
            continue

        print(f"  [{i:3d}/{total}] {name} ({pid}) team={team_id}... ", end="", flush=True)
        try:
            data = fetch_with_retries(_fetch_player_shots, pid, team_id)
            out_path.write_text(json.dumps(data))
            rows = len(data["resultSets"][0]["rowSet"])
            print(f"ok ({rows} shots)")
            ok += 1
        except Exception as e:
            print(f"FAILED: {e}")
            failed += 1
        time.sleep(RATE_LIMIT_SLEEP)

    print(f"[shots] summary: ok={ok}  skipped(existing)={skipped}  failed={failed}  total={total}")


if __name__ == "__main__":
    run()
