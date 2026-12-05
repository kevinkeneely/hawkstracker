"""
Fetch career stats for every league player (one call per player).

NBA.com's `playercareerstats` endpoint returns:
  - SeasonTotalsRegularSeason — per-season rows (GP, PTS, REB, AST, etc.)
  - CareerTotalsRegularSeason — single row of lifetime totals

We save the raw JSON per player under data/raw/<SEASON>/career_<player_id>_<date>.json
for transform_player_career.py to consume.

Dec 2 2026 (Phase 1 of the league-wide pivot): expanded from 14 Hawks players
to ~485 league players. See claude/league-wide-pivot-plan.md.

- Player IDs sourced from the latest league_base_<date>.json file (league-wide).
- Idempotent: skips any player whose career_<pid>_<today>.json already exists
  on disk, so a mid-run crash can be resumed without re-fetching from scratch.
- RATE_LIMIT_SLEEP bumped 1.0 -> 1.5s to be polite to NBA.com under the
  increased load (~485 calls = ~13 min at 1.5s).
"""

import json
import time
from datetime import date
from pathlib import Path

from pipeline import config  # noqa: F401 — triggers NBA.com header override
from nba_api.stats.endpoints import playercareerstats

from pipeline.config import SEASON, RAW_DATA_DIR
from pipeline.fetch import fetch_with_retries, TIMEOUT

RATE_LIMIT_SLEEP = 1.5  # Dec 2 2026: bumped from 1.0 for league-wide


def _fetch_career(player_id):
    """Fetch full career stats for one player."""
    result = fetch_with_retries(
        playercareerstats.PlayerCareerStats,
        player_id=player_id,
        per_mode36="Totals",   # we want raw totals, not per-36
        timeout=TIMEOUT,
    )
    return result.get_dict()


def _load_league_player_ids():
    """Read the latest league_base file to get all ~485 league player IDs
    + names. Raises if no league_base file exists (fetch_league_base must
    run first)."""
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
    name_i = h.index("PLAYER_NAME")
    return [(row[pid_i], row[name_i]) for row in rs["rowSet"]]


def run():
    today = date.today().isoformat()
    out_dir = Path(RAW_DATA_DIR) / SEASON
    out_dir.mkdir(parents=True, exist_ok=True)

    roster = _load_league_player_ids()
    total = len(roster)
    print(f"[player-career] fetching career stats for {total} league players ({SEASON})")
    print(f"[player-career] rate limit: {RATE_LIMIT_SLEEP}s between calls; idempotent (skips existing today's files)")

    ok = 0
    skipped = 0
    failed = 0
    for i, (pid, name) in enumerate(roster, 1):
        out_path = out_dir / f"career_{pid}_{today}.json"
        if out_path.exists():
            skipped += 1
            continue

        print(f"  [{i:3d}/{total}] {name} ({pid})... ", end="", flush=True)
        try:
            data = _fetch_career(pid)
            out_path.write_text(json.dumps(data))
            print("ok")
            ok += 1
        except Exception as e:
            print(f"FAILED: {e}")
            failed += 1
        time.sleep(RATE_LIMIT_SLEEP)

    print(f"[player-career] summary: ok={ok}  skipped(existing)={skipped}  failed={failed}  total={total}")


if __name__ == "__main__":
    run()
