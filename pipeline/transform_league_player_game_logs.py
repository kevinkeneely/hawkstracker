"""
Transform the raw LeagueGameLog (player mode) fetch into a slim flat file
for backtest ingestion.

Input:
  Current season:  newest data/raw/<SEASON>/league_player_games_*.json
  Past season:     data/raw/historical/<SEASON>/league_player_games.json

Output:
  app/public/league_player_game_logs-<SEASON>.json

Slim row shape (10 fields vs. the 32-field NBA.com raw):
  player_id, player_name, team_id, game_id, date, opp_tricode, home,
  min, pts, reb, ast, fg3m, stl, blk, tov

MATCHUP parsing: "ATL vs LAL" → opp=LAL, home=true. "ATL @ LAL" → opp=LAL,
home=false. These are strictly deterministic so no edge cases.

Rows are sorted chronologically (by date then game_id then player_id) so the
backtest can walk them in time order and compute rolling baselines cleanly.
"""

import argparse
import glob
import json
from pathlib import Path

from pipeline.config import SEASON

CURRENT_RAW_PATTERN = "data/raw/{season}/league_player_games_*.json"
HISTORICAL_RAW = Path("data/raw/historical/{season}/league_player_games.json")
# Backtest-only — not read by any frontend code, so kept under data/
# (gitignored) rather than app/public/ to avoid shipping ~8MB of per-
# player game-log rows to Netlify on every deploy.
PUBLIC_OUT = Path("data/backtest/league_player_game_logs-{season}.json")


def _latest_raw_path(season: str) -> Path:
    """Find the newest raw file for this season. Current season uses the
    dated-snapshot glob; past seasons use the single historical filename."""
    if season == SEASON:
        matches = sorted(glob.glob(CURRENT_RAW_PATTERN.format(season=season)))
        if not matches:
            raise FileNotFoundError(
                f"No current-season raw file found matching "
                f"{CURRENT_RAW_PATTERN.format(season=season)} — "
                f"run pipeline.fetch_league_player_game_logs first.")
        return Path(matches[-1])
    p = Path(str(HISTORICAL_RAW).format(season=season))
    if not p.exists():
        raise FileNotFoundError(
            f"Past-season raw file missing: {p} — "
            f"run pipeline.fetch_league_player_game_logs --season {season}")
    return p


def _parse_matchup(matchup: str) -> tuple[str, bool]:
    """'ATL vs LAL' → ('LAL', True home). 'ATL @ LAL' → ('LAL', False away)."""
    if " vs. " in matchup:
        return matchup.split(" vs. ", 1)[1], True
    if " vs " in matchup:
        return matchup.split(" vs ", 1)[1], True
    if " @ " in matchup:
        return matchup.split(" @ ", 1)[1], False
    # Fallback — shouldn't happen but don't crash
    return "", False


def transform_season(season: str):
    raw_path = _latest_raw_path(season)
    print(f"[tx-league-player-games] reading {raw_path}")
    raw = json.loads(raw_path.read_text())
    rs = raw["resultSets"][0]
    headers = rs["headers"]
    idx = {h: i for i, h in enumerate(headers)}

    def g(row, key):
        return row[idx[key]]

    slim_rows = []
    for row in rs["rowSet"]:
        min_played = g(row, "MIN") or 0
        opp, home = _parse_matchup(g(row, "MATCHUP") or "")
        slim_rows.append({
            "player_id":   g(row, "PLAYER_ID"),
            "player_name": g(row, "PLAYER_NAME"),
            "team_id":     g(row, "TEAM_ID"),
            "game_id":     g(row, "GAME_ID"),
            "date":        g(row, "GAME_DATE"),  # YYYY-MM-DD
            "opp":         opp,
            "home":        home,
            "min":  min_played,
            "pts":  g(row, "PTS") or 0,
            "reb":  g(row, "REB") or 0,
            "ast":  g(row, "AST") or 0,
            "fg3m": g(row, "FG3M") or 0,
            "stl":  g(row, "STL") or 0,
            "blk":  g(row, "BLK") or 0,
            "tov":  g(row, "TOV") or 0,
        })

    # Chronological sort so backtests can walk time-forward.
    slim_rows.sort(key=lambda r: (r["date"], r["game_id"], r["player_id"]))

    out_path = Path(str(PUBLIC_OUT).format(season=season))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out = {
        "season": season,
        "n_rows": len(slim_rows),
        "rows": slim_rows,
    }
    out_path.write_text(json.dumps(out))
    print(f"[tx-league-player-games] wrote {out_path} ({len(slim_rows)} rows)")


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", default=SEASON)
    args = parser.parse_args()
    transform_season(args.season)


if __name__ == "__main__":
    run()
