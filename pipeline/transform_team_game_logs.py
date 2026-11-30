"""
Split the backtest-only league_player_game_logs into per-team files for
the frontend.

Phase 7 writes a single ~1.5MB rowset (growing to ~5MB by playoffs) to
data/backtest/league_player_game_logs-<SEASON>.json — kept out of
app/public/ so every Netlify deploy didn't ship that whole blob.

Session 3 of #32 (opp player projections table) needs league-wide per-
player game logs available to the frontend. Shipping the whole file would
mean every visitor downloads 1.5-5MB on their first BoxScorePage visit.
Instead, we split by team: one ~30KB file per team under
app/public/team_game_logs/, so the frontend only ever fetches the specific
opp team's data. Browser cache then holds it for repeat visits.

Input:
  data/backtest/league_player_game_logs-<SEASON>.json

Output:
  app/public/team_game_logs/<team_id>-<SEASON>.json   (30 files)

Shape matches Hawks game_logs-<SEASON>.json exactly so projectRoster can
consume either path without changes:
  {
    "season": "2026-27",
    "team_id": 1610612737,
    "generated_at": "<iso>",
    "players": [{"id": <pid>, "name": "...", "games": [{...}, ...]}, ...]
  }

Per-game fields mirror the backtest raw set (MIN/PTS/REB/AST/3PM/STL/BLK/TOV
+ context: game_id, date, opp_tricode, home_away). Advanced stats
(efg_pct, off_rating, poss, etc.) are NOT included — if a future
projection phase needs them for opp, this transform must be extended.
"""

import argparse
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from pipeline.config import SEASON

SRC = Path("data/backtest/league_player_game_logs-{season}.json")
OUT_DIR = Path("app/public/team_game_logs")


def _normalize_game(row: dict) -> dict:
    """Backtest raw uses opp/home; Hawks game_logs uses opp_tricode/home_away.
    Match the Hawks shape so both files feed projectRoster identically and a
    future consolidation into one data path is a rename-free refactor."""
    return {
        "game_id":     row["game_id"],
        "date":        row["date"],
        "opp_tricode": row.get("opp") or row.get("opp_tricode", ""),
        "home_away":   "home" if row.get("home") else "away",
        "min":  row.get("min"),
        "pts":  row.get("pts"),
        "reb":  row.get("reb"),
        "ast":  row.get("ast"),
        "fg3m": row.get("fg3m"),
        "stl":  row.get("stl"),
        "blk":  row.get("blk"),
        "tov":  row.get("tov"),
    }


def run(season: str) -> None:
    src_path = Path(str(SRC).format(season=season))
    if not src_path.exists():
        raise FileNotFoundError(
            f"Missing {src_path}. Run pipeline.transform_league_player_game_logs first."
        )

    data = json.loads(src_path.read_text())
    rows = data.get("rows", [])

    # Group: team_id → player_id → list of games
    by_team: dict[int, dict[int, dict]] = defaultdict(lambda: defaultdict(lambda: {"name": "", "games": []}))
    for row in rows:
        tid = row["team_id"]
        pid = row["player_id"]
        by_team[tid][pid]["name"] = row.get("player_name", "")
        by_team[tid][pid]["games"].append(_normalize_game(row))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    for tid, players in by_team.items():
        # Sort each player's games chronologically (oldest → newest).
        # projectRoster slices "last N" so chronology matters.
        for pdata in players.values():
            pdata["games"].sort(key=lambda g: (g["date"], g["game_id"]))

        out = {
            "season": season,
            "team_id": tid,
            "generated_at": generated_at,
            "players": [
                {"id": pid, "name": pdata["name"], "games": pdata["games"]}
                for pid, pdata in sorted(players.items())
            ],
        }
        out_path = OUT_DIR / f"{tid}-{season}.json"
        out_path.write_text(json.dumps(out, separators=(",", ":")))

    print(f"Wrote {len(by_team)} per-team files to {OUT_DIR}/*-{season}.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", default=SEASON)
    args = parser.parse_args()
    run(args.season)
