"""
One-off: backfill per-player shot-chart data for 2025-26 from the rosters
file we already have on disk, instead of calling commonallplayers (which
may return 2026-27 rosters even when we pass season=2025-26).

Reads:  app/public/team_rosters-2025-26.json  (every player on a
        2025-26 roster across 30 teams)
Writes: data/raw/2025-26/league_shots/shots_<player_id>_<today>.json

Reuses fetch_player_shots() from pipeline.fetch_league_shots so the raw
file format matches what transform_shots.py expects.

Usage:
  HAWKSTRACKER_SEASON=2025-26 .venv/bin/python3 scripts/backfill-shots-2025-26.py

The HAWKSTRACKER_SEASON env var is required — it routes RAW_DIR +
SEASON API param to 2025-26 instead of today's current season.
"""

import json
import time
from datetime import date
from pathlib import Path

from pipeline.config import SEASON
from pipeline.fetch_league_shots import RAW_DIR, SLEEP_BETWEEN_CALLS, fetch_player_shots

ROSTERS_PATH = Path("app/public") / f"team_rosters-{SEASON}.json"


def load_players_from_rosters() -> list[dict]:
    """Read team_rosters-<SEASON>.json and flatten to a list of {id, name,
    team_id} dicts matching the shape fetch_player_shots() expects."""
    data = json.loads(ROSTERS_PATH.read_text())
    out = []
    for team_id_str, team in data["teams"].items():
        team_id = int(team_id_str)
        for player in team.get("players", []):
            out.append({
                "id": player["player_id"],
                "name": player["name"],
                "team_id": team_id,
            })
    return out


def run():
    # Dec 29 2026: removed hardcoded assert SEASON == '2025-26'. The script
    # now works for any historical season — set HAWKSTRACKER_SEASON env var
    # and pipeline.config.SEASON routes RAW_DIR + ROSTERS_PATH accordingly.
    # Needed for HIM v3 zone shooting backfill on 2023-24 and 2024-25.
    if not SEASON:
        raise RuntimeError("SEASON is empty. Set HAWKSTRACKER_SEASON=YYYY-YY.")
    print(f"[backfill-shots] season={SEASON}")
    assert ROSTERS_PATH.exists(), f"Missing {ROSTERS_PATH}"

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    today = date.today().isoformat()

    players = load_players_from_rosters()
    print(f"[backfill-shots] {len(players)} players from {ROSTERS_PATH}")
    print(f"[backfill-shots] writing raw files to {RAW_DIR}")
    print(f"[backfill-shots] rate limit: {SLEEP_BETWEEN_CALLS}s between calls")
    print(f"[backfill-shots] estimated runtime: ~{len(players) * (SLEEP_BETWEEN_CALLS + 1.0) / 60:.0f} min")

    total_shots = 0
    skipped = 0
    failed = 0
    start = time.time()

    for i, player in enumerate(players, 1):
        try:
            n = fetch_player_shots(player, today)
            total_shots += n
            if n == 0:
                skipped += 1
        except Exception as e:
            failed += 1
            print(f"[backfill-shots] FAILED {player['name']} (id={player['id']}): {e}")

        if i % 25 == 0:
            elapsed = time.time() - start
            print(
                f"[backfill-shots] {i}/{len(players)} "
                f"({total_shots:,} shots, {skipped} empty, {failed} failed, "
                f"{elapsed/60:.1f} min elapsed)"
            )

        time.sleep(SLEEP_BETWEEN_CALLS)

    elapsed = time.time() - start
    print(
        f"[backfill-shots] DONE in {elapsed/60:.1f} min — "
        f"{len(players) - skipped - failed} players written "
        f"({failed} failed, {skipped} had zero shots), "
        f"{total_shots:,} total shots"
    )


if __name__ == "__main__":
    run()
