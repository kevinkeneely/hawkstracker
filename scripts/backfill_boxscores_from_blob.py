"""One-off backfill: pull every box score on R2 Blob down to app/public/boxscores/.

Enumerates game IDs from the local league schedule and tries every known
box-score type's public URL for each. 200 means it exists on the Blob and
gets saved locally; 404 means it was never uploaded (expected for recent
games where tracking endpoints haven't populated yet) and is skipped.

Idempotent — files already present locally are skipped before the HTTP
check. Safe to re-run; ends up as a no-op after a full sync.

Deliberately uses the Blob's public URL (no R2 auth) so this can run from
anywhere a .venv with `requests` installed exists. The authoritative
store is still R2; local copies are a read cache for pipeline transforms
like build_player_games.py that need deflections (hustle) and astd_fgm
(scoring) alongside the traditional PlayerStats already written locally.

Added Dec 28, 2026 alongside the fetch_league_boxscores.py local-copy
side-effect, in service of the HIM metric build.

Reads: app/public/league_schedule-<SEASON>.json
Writes: app/public/boxscores/<gid>[-<suffix>].json
"""
import json
import sys
import time
from pathlib import Path

import requests

R2_PUBLIC_URL_BASE = "https://pub-1576a7e81e164bd5bf0379f1754125c8.r2.dev"

# One suffix per box-score type fetch_league_boxscores.py uploads.
# Empty suffix = traditional.
SUFFIXES = ["", "-advanced", "-hustle", "-player-track", "-scoring", "-summary"]

LOCAL_ROOT = Path("app/public")
BOX_DIR = LOCAL_ROOT / "boxscores"
SLEEP_BETWEEN_DOWNLOADS = 0.03  # ~30/sec cap


def collect_played_game_ids(seasons=("2026-27", "2025-26")):
    """Union of 'Final' game IDs across the given seasons' schedules."""
    NBA_TEAM_IDS = frozenset(str(tid) for tid in range(1610612737, 1610612767))
    ids = set()
    for season in seasons:
        sched_path = LOCAL_ROOT / f"league_schedule-{season}.json"
        if not sched_path.exists():
            print(f"[backfill-boxes] note: {sched_path.name} not found, skipping")
            continue
        s = json.loads(sched_path.read_text())
        for tid, tinfo in s.get("schedules_by_team", {}).items():
            if tid not in NBA_TEAM_IDS:
                continue
            for g in tinfo.get("games", []):
                if g.get("status_code") == 3 and g.get("game_id"):
                    gid = g["game_id"]
                    # Keep regular season (002), playoffs (004), play-in (005)
                    if gid[:3] in ("002", "004", "005"):
                        ids.add(gid)
    return sorted(ids)


def run():
    BOX_DIR.mkdir(parents=True, exist_ok=True)

    print("[backfill-boxes] collecting played game ids from local schedules ...")
    gids = collect_played_game_ids()
    print(f"[backfill-boxes] {len(gids):,} played games across loaded seasons")

    total = len(gids) * len(SUFFIXES)
    print(f"[backfill-boxes] checking {total:,} (game, type) combinations")

    pulled = 0
    skipped_local = 0
    skipped_404 = 0
    failed = 0

    for i, gid in enumerate(gids, 1):
        for suffix in SUFFIXES:
            name = f"{gid}{suffix}.json"
            local_path = BOX_DIR / name
            if local_path.exists():
                skipped_local += 1
                continue

            url = f"{R2_PUBLIC_URL_BASE}/boxscores/{name}"
            try:
                r = requests.get(url, timeout=20)
                if r.status_code == 404:
                    skipped_404 += 1
                    continue
                r.raise_for_status()
                local_path.write_bytes(r.content)
                pulled += 1
                time.sleep(SLEEP_BETWEEN_DOWNLOADS)
            except Exception as e:
                print(f"[backfill-boxes]   FAILED {name}: {e}")
                failed += 1

        if i % 50 == 0:
            print(f"[backfill-boxes] {i}/{len(gids)} games — "
                  f"pulled={pulled} local={skipped_local} "
                  f"404={skipped_404} failed={failed}")

    print(f"\n[backfill-boxes] done — pulled={pulled:,} "
          f"already_local={skipped_local:,} "
          f"not_on_blob={skipped_404:,} failed={failed:,}")
    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    run()
