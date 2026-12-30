"""
One-off: fetch 30 team rosters for a specific historical season.

Works around a bug in scripts/backfill_2024_25.py where ROSTERS_DIR is
computed at module import time from SEASON, so --season X still writes
rosters to the ORIGINAL season's dir. This script computes dir inside
run() so --season actually works.

Dec 29, 2026: written for HIM v3 zone shooting prep (need 2023-24 rosters
to drive shot backfill).
"""
import argparse
import json
import time
from pathlib import Path

from nba_api.stats.endpoints import commonteamroster
from pipeline.fetch import TIMEOUT, fetch_with_retries

NBA_TEAM_IDS = list(range(1610612737, 1610612767))


def run(season: str, sleep: float = 1.0):
    rosters_dir = Path("data/raw") / season / "rosters"
    rosters_dir.mkdir(parents=True, exist_ok=True)

    missing = []
    for tid in NBA_TEAM_IDS:
        p = rosters_dir / f"{tid}.json"
        if p.exists() and p.stat().st_size > 100:
            continue
        missing.append(tid)

    print(f"[rosters-{season}] fetching {len(missing)}/{len(NBA_TEAM_IDS)} team rosters")
    print(f"[rosters-{season}] writing to {rosters_dir}")

    for i, tid in enumerate(missing, 1):
        try:
            ep = fetch_with_retries(
                commonteamroster.CommonTeamRoster,
                team_id=tid, season=season, timeout=TIMEOUT,
            )
            data = json.loads(ep.get_json())
            (rosters_dir / f"{tid}.json").write_text(json.dumps(data))
            print(f"  [{i}/{len(missing)}] {tid} OK")
        except Exception as e:
            print(f"  [{i}/{len(missing)}] {tid} FAILED: {e}")
        time.sleep(sleep)

    print(f"[rosters-{season}] done. {len(list(rosters_dir.glob('*.json')))} rosters on disk.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", required=True, help="e.g. 2023-24")
    parser.add_argument("--sleep", type=float, default=1.0)
    args = parser.parse_args()
    run(season=args.season, sleep=args.sleep)
