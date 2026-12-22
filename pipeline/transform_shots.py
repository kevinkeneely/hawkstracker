"""Transform raw shot files into per-player app/public/shots/<id>.json files.

Pulls only the fields the UI needs (coordinates + made/missed + shot type).
Smaller payloads = faster browser load when opening a profile page.
"""

import json
from datetime import date
from pathlib import Path

from pipeline.config import SEASON, RAW_DATA_DIR

OUT_DIR_PUBLIC = Path("app/public/shots")
OUT_DIR_DATA = Path("data/shots")

# Columns we keep from NBA.com's shotchartdetail response.
# LOC_X/LOC_Y are in the standard NBA coordinate system
# (hoop at 0,0; units = 0.1 feet; court is -250..250 wide).
FIELDS = {
    "LOC_X": "x",
    "LOC_Y": "y",
    "SHOT_MADE_FLAG": "made",     # 0 or 1
    "SHOT_TYPE": "type",          # "2PT Field Goal" or "3PT Field Goal"
    "SHOT_DISTANCE": "dist",      # in feet
    "SHOT_ZONE_BASIC": "zone",    # "Restricted Area", "Mid-Range", etc.
    "GAME_ID": "game_id",         # Added Dec 21, 2026 — needed by
                                  # backfill_traded_player_shots.py so
                                  # already-fetched shots dedup correctly
                                  # against new fetches for traded players.
                                  # Without it, the backfill script can't
                                  # tell which teams are already covered
                                  # and re-fetches everything → duplicates.
                                  # See post-launch-followups #41.
}


def _load_hawks_player_ids():
    """Load all ~485 league player IDs from the latest league_base file.

    Dec 2 2026 (Phase 1 of the league-wide pivot): name kept for backward
    compatibility with run(); actual scope is now league-wide. See
    claude/league-wide-pivot-plan.md.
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
    return [row[pid_i] for row in rs["rowSet"]]


def _transform_one(pid):
    """Read the latest raw shot file for one player, return list of trimmed shots.

    Picks the newest shots_{pid}_*.json on disk rather than today's date, so
    manual re-runs tolerate stale data (same policy as load_raw in transform.py).
    Returns an empty list if no shot file exists yet.

    Format contract (Dec 6 2026): raw files MUST be in NBA API "get_dict()"
    shape with resultSets[0].headers + rowSet. Both fetch_shots.py (Hawks)
    and fetch_league_shots.py (league-wide) must save in this format. If a
    new fetcher ever writes the normalized shape ({"Shot_Chart_Detail": [...]})
    this assertion crashes LOUDLY so the problem is caught at the pipeline
    step rather than silently producing empty output files — which is how we
    lost 557 non-Hawks 2025-26 shot files before this guardrail landed.
    """
    files = sorted((Path(RAW_DATA_DIR) / SEASON).glob(f"shots_{pid}_*.json"))
    if not files:
        return []
    with open(files[-1]) as f:
        raw = json.load(f)

    if "resultSets" not in raw:
        raise ValueError(
            f"[transform_shots] {files[-1]} is not in get_dict() format "
            f"(missing 'resultSets' key — top-level keys: {list(raw.keys())}). "
            f"The fetcher that wrote this file must use endpoint.get_dict(), "
            f"not endpoint.get_normalized_dict(). See post-launch followups #40."
        )

    rs = raw["resultSets"][0]
    headers = rs["headers"]
    idx = {h: headers.index(h) for h in FIELDS.keys()}

    shots = []
    for row in rs["rowSet"]:
        shots.append({out_key: row[idx[in_key]] for in_key, out_key in FIELDS.items()})
    return shots


def run():
    OUT_DIR_PUBLIC.mkdir(parents=True, exist_ok=True)
    OUT_DIR_DATA.mkdir(parents=True, exist_ok=True)

    player_ids = _load_hawks_player_ids()
    # Loud-failure companion to the format assertion in _transform_one: count
    # raw files on disk before iterating. If the count is 0 — or far below the
    # player_ids count — a fetcher likely wrote to the wrong directory (Dec 6
    # 2026 bug: fetch_league_shots wrote to a league_shots/ subdir transform
    # didn't look at). See post-launch followups #40.
    raw_count = len(list((Path(RAW_DATA_DIR) / SEASON).glob("shots_*.json")))
    print(f"[shots] transforming shots for {len(player_ids)} league players")
    print(f"[shots] raw files on disk at data/raw/{SEASON}/shots_*.json: {raw_count}")
    if raw_count == 0:
        raise ValueError(
            f"[transform_shots] NO raw shot files in data/raw/{SEASON}/ "
            f"(looking for shots_*.json, flat — no subdirs). Either no fetch has "
            f"run yet, or a fetcher wrote to the wrong location. "
            f"See post-launch followups #40."
        )

    for pid in player_ids:
        shots = _transform_one(pid)
        for out_dir in (OUT_DIR_DATA, OUT_DIR_PUBLIC):
            with open(out_dir / f"{pid}-{SEASON}.json", "w") as f:
                json.dump(shots, f)
        print(f"  wrote {len(shots)} shots for player {pid}")

    print("Done.")


if __name__ == "__main__":
    run()