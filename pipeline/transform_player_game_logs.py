"""
Transform the raw LeagueGameLog (player mode) fetch into PER-PLAYER public
JSON files the frontend's Game Logs tab on each player profile reads.

This is the PUBLIC transform — distinct from `transform_league_player_game_logs.py`
(which slims to 10 fields for the Phase 7 backtest under `data/backtest/`).
Both read the same raw file; this one writes one file per player under
`app/public/player_game_logs/` with all columns the frontend needs, plus
pre-computed season totals + averages.

Why per-player files instead of one big league-wide file:
  A user viewing one player's profile should only download that player's
  ~20-80 game rows (~15-20 KB), not the entire ~45,000-row league-wide
  dataset (~11 MB at season end). Netlify's CDN serves ~550 small files
  as cheaply as one big one, and the download cost scales with usage
  rather than season length.

Input:
  Current season:  newest data/raw/<SEASON>/league_player_games_*.json
  Past season:     data/raw/historical/<SEASON>/league_player_games.json
  Plus:            app/public/league_team_games-<SEASON>.json
                   (for Result column "W 118-110" — joins game_id → team pts/opp pts)

Output:
  app/public/player_game_logs/<player_id>-<SEASON>.json  (one per player)

Per-game row shape (26 fields, mirrors bbref's player game log columns
minus GS which LeagueGameLog doesn't return):
  game_id, date, team_id, team_tricode, opp_tricode, home, wl,
  team_pts, opp_pts, min,
  fgm, fga, fg_pct, fg3m, fg3a, fg3_pct, ftm, fta, ft_pct,
  oreb, dreb, reb, ast, stl, blk, tov, pf, pts,
  ts_pct, efg_pct, plus_minus

Games are sorted date ASC (oldest first, Game 1 at top) — matches bbref.

Each file also includes:
  totals  — season sums (counting stats) + ratio stats computed from season totals
  averages — per-game averages (counting stats) + ratio stats from season totals
            NOT averages of per-game ratios (ratio-of-ratios bias)
"""

import argparse
import glob
import json
from datetime import datetime, timezone
from pathlib import Path

from pipeline.config import SEASON

CURRENT_RAW_PATTERN = "data/raw/{season}/league_player_games_*.json"
HISTORICAL_RAW = "data/raw/historical/{season}/league_player_games.json"
LEAGUE_TEAM_GAMES = "app/public/league_team_games-{season}.json"
OUT_DIR = "app/public/player_game_logs"


def _latest_raw_path(season: str) -> Path:
    """Same date-tolerant glob pattern used by transform_league_player_game_logs."""
    if season == SEASON:
        matches = sorted(glob.glob(CURRENT_RAW_PATTERN.format(season=season)))
        if not matches:
            raise FileNotFoundError(
                f"No current-season raw file found matching "
                f"{CURRENT_RAW_PATTERN.format(season=season)} — "
                f"run pipeline.fetch_league_player_game_logs first.")
        return Path(matches[-1])
    p = Path(HISTORICAL_RAW.format(season=season))
    if not p.exists():
        raise FileNotFoundError(
            f"Past-season raw file missing: {p} — "
            f"run pipeline.fetch_league_player_game_logs --season {season}")
    return p


def _parse_matchup(matchup: str) -> tuple[str, bool]:
    """'ATL vs. LAL' → ('LAL', True home). 'ATL @ LAL' → ('LAL', False away).
    Matches the parser in transform_league_player_game_logs.py for consistency."""
    if " vs. " in matchup:
        return matchup.split(" vs. ", 1)[1], True
    if " vs " in matchup:
        return matchup.split(" vs ", 1)[1], True
    if " @ " in matchup:
        return matchup.split(" @ ", 1)[1], False
    return "", False


def _ts_pct(pts, fga, fta):
    """True Shooting %: PTS / (2 * (FGA + 0.44 * FTA)).
    Returns None when denominator is 0 (0 FGA and 0 FTA — no scoring attempts)."""
    denom = 2 * (fga + 0.44 * fta)
    if denom == 0:
        return None
    return pts / denom


def _efg_pct(fgm, fg3m, fga):
    """Effective FG%: (FGM + 0.5 * 3PM) / FGA.
    Returns None when FGA is 0."""
    if fga == 0:
        return None
    return (fgm + 0.5 * fg3m) / fga


def _load_team_scores(season: str) -> dict:
    """Build a {(team_id_str, game_id): {team_pts, opp_pts}} lookup from
    league_team_games. Used for the Result column — the raw LeagueGameLog
    endpoint returns WL letter only, not the game score.

    Returns {} when the file is missing (e.g. during a from-scratch test run)
    so the transform doesn't crash; team_pts/opp_pts stay None on those rows."""
    p = Path(LEAGUE_TEAM_GAMES.format(season=season))
    if not p.exists():
        print(f"[tx-player-game-logs] WARN: {p} missing — team_pts/opp_pts will be None")
        return {}
    data = json.loads(p.read_text())
    lookup = {}
    for team_id, games in data.get("games_by_team", {}).items():
        for g in games:
            lookup[(str(team_id), str(g["game_id"]))] = {
                "team_pts": g.get("pts"),
                "opp_pts": g.get("opp_pts"),
            }
    return lookup


def transform_season(season: str):
    raw_path = _latest_raw_path(season)
    print(f"[tx-player-game-logs] reading {raw_path}")
    raw = json.loads(raw_path.read_text())
    rs = raw["resultSets"][0]
    headers = rs["headers"]
    idx = {h: i for i, h in enumerate(headers)}

    def g(row, key):
        return row[idx[key]]

    team_scores = _load_team_scores(season)
    print(f"[tx-player-game-logs] loaded {len(team_scores)} team-game score pairs")

    # Group rows by player_id
    by_player = {}
    for row in rs["rowSet"]:
        pid = g(row, "PLAYER_ID")
        name = g(row, "PLAYER_NAME")
        team_id = g(row, "TEAM_ID")
        team_tri = g(row, "TEAM_ABBREVIATION")
        game_id = g(row, "GAME_ID")
        date = g(row, "GAME_DATE")
        opp, home = _parse_matchup(g(row, "MATCHUP") or "")

        fgm = g(row, "FGM") or 0
        fga = g(row, "FGA") or 0
        fg3m = g(row, "FG3M") or 0
        fta = g(row, "FTA") or 0
        pts = g(row, "PTS") or 0

        scores = team_scores.get((str(team_id), str(game_id)), {})

        row_obj = {
            "game_id": game_id,
            "date": date,
            "team_id": team_id,
            "team_tricode": team_tri,
            "opp_tricode": opp,
            "home": home,
            "wl": g(row, "WL"),
            "team_pts": scores.get("team_pts"),
            "opp_pts": scores.get("opp_pts"),
            "min": g(row, "MIN") or 0,
            "fgm": fgm,
            "fga": fga,
            "fg_pct": g(row, "FG_PCT"),
            "fg3m": fg3m,
            "fg3a": g(row, "FG3A") or 0,
            "fg3_pct": g(row, "FG3_PCT"),
            "ftm": g(row, "FTM") or 0,
            "fta": fta,
            "ft_pct": g(row, "FT_PCT"),
            "oreb": g(row, "OREB") or 0,
            "dreb": g(row, "DREB") or 0,
            "reb": g(row, "REB") or 0,
            "ast": g(row, "AST") or 0,
            "stl": g(row, "STL") or 0,
            "blk": g(row, "BLK") or 0,
            "tov": g(row, "TOV") or 0,
            "pf": g(row, "PF") or 0,
            "pts": pts,
            "ts_pct": _ts_pct(pts, fga, fta),
            "efg_pct": _efg_pct(fgm, fg3m, fga),
            "plus_minus": g(row, "PLUS_MINUS") or 0,
        }

        if pid not in by_player:
            by_player[pid] = {"name": name, "games": []}
        by_player[pid]["games"].append(row_obj)

    # Build each per-player file
    out_dir = Path(OUT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now(timezone.utc).isoformat()
    written = 0

    for pid, bundle in by_player.items():
        # Sort games ASC by date (oldest first, Game 1 at top) — matches bbref's
        # default and Kevin's call Dec 1 after seeing both. "What did they do
        # lately" scrolls to the bottom of the table.
        games = sorted(bundle["games"], key=lambda r: (r["date"], r["game_id"]))

        # Latest team (for the profile header). After a trade mid-season this is
        # the team the player is on NOW, not their season-average team.
        latest = games[-1] if games else None

        totals = _compute_totals(games)
        averages = _compute_averages(totals, len(games))

        out = {
            "season": season,
            "player_id": pid,
            "player_name": bundle["name"],
            "team_id_latest": latest["team_id"] if latest else None,
            "team_tricode_latest": latest["team_tricode"] if latest else None,
            "generated_at": generated_at,
            "games": games,
            "totals": totals,
            "averages": averages,
        }

        out_path = out_dir / f"{pid}-{season}.json"
        out_path.write_text(json.dumps(out))
        written += 1

    print(f"[tx-player-game-logs] wrote {written} per-player files to {out_dir}/")


def _compute_totals(games: list) -> dict:
    """Sum counting stats across the season. Ratio stats (fg_pct, fg3_pct,
    ft_pct, ts_pct, efg_pct) computed from those sums — NOT averaged from
    per-game values, which would be ratio-of-ratios bias."""
    sum_min = sum(g["min"] for g in games)
    sum_fgm = sum(g["fgm"] for g in games)
    sum_fga = sum(g["fga"] for g in games)
    sum_fg3m = sum(g["fg3m"] for g in games)
    sum_fg3a = sum(g["fg3a"] for g in games)
    sum_ftm = sum(g["ftm"] for g in games)
    sum_fta = sum(g["fta"] for g in games)
    sum_oreb = sum(g["oreb"] for g in games)
    sum_dreb = sum(g["dreb"] for g in games)
    sum_reb = sum(g["reb"] for g in games)
    sum_ast = sum(g["ast"] for g in games)
    sum_stl = sum(g["stl"] for g in games)
    sum_blk = sum(g["blk"] for g in games)
    sum_tov = sum(g["tov"] for g in games)
    sum_pf = sum(g["pf"] for g in games)
    sum_pts = sum(g["pts"] for g in games)
    sum_pm = sum(g["plus_minus"] for g in games)

    return {
        "games": len(games),
        "min": sum_min,
        "fgm": sum_fgm,
        "fga": sum_fga,
        "fg_pct": (sum_fgm / sum_fga) if sum_fga > 0 else None,
        "fg3m": sum_fg3m,
        "fg3a": sum_fg3a,
        "fg3_pct": (sum_fg3m / sum_fg3a) if sum_fg3a > 0 else None,
        "ftm": sum_ftm,
        "fta": sum_fta,
        "ft_pct": (sum_ftm / sum_fta) if sum_fta > 0 else None,
        "oreb": sum_oreb,
        "dreb": sum_dreb,
        "reb": sum_reb,
        "ast": sum_ast,
        "stl": sum_stl,
        "blk": sum_blk,
        "tov": sum_tov,
        "pf": sum_pf,
        "pts": sum_pts,
        "ts_pct": _ts_pct(sum_pts, sum_fga, sum_fta),
        "efg_pct": _efg_pct(sum_fgm, sum_fg3m, sum_fga),
        "plus_minus": sum_pm,
    }


def _compute_averages(totals: dict, n_games: int) -> dict:
    """Per-game averages for counting stats. Ratio stats carried over from
    totals (which were computed from season sums), not averaged per-game."""
    if n_games == 0:
        return {}
    def avg(k):
        v = totals.get(k)
        return (v / n_games) if v is not None else None
    return {
        "games": n_games,
        "min": avg("min"),
        "fgm": avg("fgm"),
        "fga": avg("fga"),
        "fg_pct": totals["fg_pct"],
        "fg3m": avg("fg3m"),
        "fg3a": avg("fg3a"),
        "fg3_pct": totals["fg3_pct"],
        "ftm": avg("ftm"),
        "fta": avg("fta"),
        "ft_pct": totals["ft_pct"],
        "oreb": avg("oreb"),
        "dreb": avg("dreb"),
        "reb": avg("reb"),
        "ast": avg("ast"),
        "stl": avg("stl"),
        "blk": avg("blk"),
        "tov": avg("tov"),
        "pf": avg("pf"),
        "pts": avg("pts"),
        "ts_pct": totals["ts_pct"],
        "efg_pct": totals["efg_pct"],
        "plus_minus": avg("plus_minus"),
    }


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", default=SEASON)
    args = parser.parse_args()
    transform_season(args.season)


if __name__ == "__main__":
    run()
