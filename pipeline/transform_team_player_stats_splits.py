"""
Build per-team per-game stat splits for traded players.

post-launch-followups #42 — v1 (Traditional-only scope).

Problem: team_player_stats-<team_id>-<season>.json stores FULL-SEASON
aggregated stats on every player entry, even for mid-season-traded
players. So Trae Young's WAS entry shows GP=15 (his ATL+WAS total)
rather than GP=5 (his WAS-only games).

Design rule (Kevin, Dec 17):
  "player profile and comparison sections should display his total
   season stats. The only time his stats specifically for the Nuggets
   and Clippers should appear is when I am strictly looking at the
   Player Stats tab for those teams."

This script derives per-team splits from app/public/player_game_logs
(which has per-game stats tagged with team_tricode), aggregates them
per (player, team) pair, and writes them to a sibling file:
  app/public/team_player_stats_splits-<team_id>-<season>.json

Only players with games across MULTIPLE teams get entries here.
PlayerStatsPage.jsx fetches this file in addition to the main
team_player_stats and merges split entries wholesale for the
affected players. Player profile + Compare keep reading only the
main file, so they continue to show full-season stats (per the rule).

Scope (v1 — Traditional columns only):
  - Counting stats: pts, reb (+ oreb/dreb breakdown), ast, stl, blk, tov
  - Per-game averages: ppg, rpg, apg, spg, bpg, orpg, drpg, topg, mpg
  - Per-36: ppg_p36, rpg_p36, apg_p36, spg_p36, bpg_p36, tov_p36
  - Shooting %: fg_pct, fg3_pct, ft_pct (computed from totals, ratio-of-ratios safe)
  - Advanced shooting %: ts_pct, efg_pct (computed from totals)
  - Shooting totals: fgm/fga/fg3m/fg3a/ftm/fta
  - Season totals: pts_total, reb_total, ast_total, stl_total, blk_total, tov_total

NOT covered (v2 — see post-launch-followups #46):
  - Advanced rates: usg_pct, ast_pct, tov_pct, reb_pct, off_rating,
    def_rating, net_rating, pace, fta_rate (not in game logs; would
    need separate Dashboard API calls)
  - Hustle stats (no per-team endpoint)
  - Tracking stats (no per-team endpoint)
  - Custom metrics (PER/FFOS/PIS/TWI+/RAPM) — computed league-wide
    on full-season samples
  - Percentile fields (pctile): computing per-team-split pctiles
    against a season-long league pool would be a tortured comparison;
    frontend knows to skip pctile shading when pctile field is missing.
"""

import json
import os
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path


SEASON = os.environ.get("HAWKSTRACKER_SEASON", "2026-27")

GAME_LOGS_DIR = Path("app/public/player_game_logs")
OUT_DIR = Path("app/public")
TEAM_ROSTERS = Path(f"app/public/team_rosters-{SEASON}.json")

# Fields to pull from each game entry in player_game_logs
# (names match what transform_player_game_logs.py writes).
# Totals are summed; averages computed from totals; shooting % from totals.
COUNT_FIELDS = ["pts", "reb", "oreb", "dreb", "ast", "stl", "blk", "tov", "pf",
                "fgm", "fga", "fg3m", "fg3a", "ftm", "fta"]
MIN_FIELD = "min"  # per-game minutes string or float


def _parse_min(mn):
    """player_game_logs.py stores min as a float or int — accept either."""
    if mn is None:
        return 0.0
    if isinstance(mn, (int, float)):
        return float(mn)
    # defensive — handle "mm:ss" if we ever see it
    try:
        parts = str(mn).split(":")
        if len(parts) == 2:
            return int(parts[0]) + int(parts[1]) / 60.0
        return float(mn)
    except (ValueError, TypeError):
        return 0.0


def _aggregate_team_games(games):
    """
    games is a list of game-log entries all from the SAME team for a
    given player. Returns a dict matching the fields hawksData.players[]
    exposes for the Traditional tab + its shooting sub-columns.
    """
    gp = len(games)
    if gp == 0:
        return None

    totals = {f: 0 for f in COUNT_FIELDS}
    min_total = 0.0
    for g in games:
        for f in COUNT_FIELDS:
            v = g.get(f)
            if v is not None:
                totals[f] += v
        min_total += _parse_min(g.get(MIN_FIELD))

    # Per-game averages
    out = {
        "gp": gp,
        "min_total": round(min_total, 2),
        "mpg": round(min_total / gp, 2) if gp else 0,

        # Totals (keyed as hawksData uses — <stat>_total)
        "pts_total": totals["pts"],
        "reb_total": totals["reb"],
        "oreb_total": totals["oreb"],
        "dreb_total": totals["dreb"],
        "ast_total": totals["ast"],
        "stl_total": totals["stl"],
        "blk_total": totals["blk"],
        "tov_total": totals["tov"],
        "pf_total": totals["pf"],
        "fgm_total": totals["fgm"],
        "fga_total": totals["fga"],
        "fg3m_total": totals["fg3m"],
        "fg3a_total": totals["fg3a"],
        "ftm_total": totals["ftm"],
        "fta_total": totals["fta"],

        # Per-game averages
        "ppg": round(totals["pts"] / gp, 1),
        "rpg": round(totals["reb"] / gp, 1),
        "orpg": round(totals["oreb"] / gp, 1),
        "drpg": round(totals["dreb"] / gp, 1),
        "apg": round(totals["ast"] / gp, 1),
        "spg": round(totals["stl"] / gp, 1),
        "bpg": round(totals["blk"] / gp, 1),
        "tov": round(totals["tov"] / gp, 1),  # topg on frontend reads this key
    }

    # Per-36 (counting stats / minutes * 36)
    if min_total > 0:
        p36 = lambda total: round((total / min_total) * 36, 2)
        out.update({
            "ppg_p36": p36(totals["pts"]),
            "rpg_p36": p36(totals["reb"]),
            "apg_p36": p36(totals["ast"]),
            "spg_p36": p36(totals["stl"]),
            "bpg_p36": p36(totals["blk"]),
            "tov_p36": p36(totals["tov"]),
        })

    # Shooting percentages from totals (NOT from game-by-game average
    # — that produces ratio-of-ratios bias)
    out["fg_pct"] = round(totals["fgm"] / totals["fga"], 3) if totals["fga"] else None
    out["fg3_pct"] = round(totals["fg3m"] / totals["fg3a"], 3) if totals["fg3a"] else None
    out["ft_pct"] = round(totals["ftm"] / totals["fta"], 3) if totals["fta"] else None

    # eFG% and TS% from totals
    fga = totals["fga"]
    if fga:
        out["efg_pct"] = round((totals["fgm"] + 0.5 * totals["fg3m"]) / fga, 3)
        # FTr (free-throw rate) = FTA / FGA — derivable from totals,
        # no API cost. Advanced-tab column.
        out["fta_rate"] = round(totals["fta"] / fga, 3)

    tsa_denom = totals["fga"] + 0.44 * totals["fta"]
    if tsa_denom > 0:
        out["ts_pct"] = round(totals["pts"] / (2 * tsa_denom), 3)

    return out


def _load_team_advanced(team_id):
    """
    Load the newest team_advanced_splits raw for a team. Returns a dict
    mapping player_id -> dict of advanced fields from NBA.com's
    TeamPlayerDashboard (MeasureType=Advanced). These are already
    team-filtered — every stat reflects only this player's games for
    this team. Returns empty dict if no raw file exists.
    """
    raws = sorted(Path("data/raw", SEASON).glob(f"team_advanced_splits_{team_id}_*.json"))
    if not raws:
        return {}
    try:
        d = json.loads(raws[-1].read_text())
    except Exception:
        return {}
    for rs in d.get("resultSets", []):
        if rs.get("name") == "PlayersSeasonTotals":
            headers = rs["headers"]
            try:
                idx = {
                    "player_id": headers.index("PLAYER_ID"),
                    "off_rating": headers.index("OFF_RATING"),
                    "def_rating": headers.index("DEF_RATING"),
                    "net_rating": headers.index("NET_RATING"),
                    "ast_pct": headers.index("AST_PCT"),
                    "oreb_pct": headers.index("OREB_PCT"),
                    "dreb_pct": headers.index("DREB_PCT"),
                    "reb_pct": headers.index("REB_PCT"),
                    "tov_pct": headers.index("E_TOV_PCT"),   # individual estimated TOV%
                    "usg_pct": headers.index("USG_PCT"),
                    "pace": headers.index("PACE"),
                    "pie": headers.index("PIE"),
                }
            except ValueError:
                return {}
            out = {}
            for row in rs["rowSet"]:
                pid = row[idx["player_id"]]
                out[pid] = {
                    "off_rating": row[idx["off_rating"]],
                    "def_rating": row[idx["def_rating"]],
                    "net_rating": row[idx["net_rating"]],
                    "ast_pct": row[idx["ast_pct"]],
                    "oreb_pct": row[idx["oreb_pct"]],
                    "dreb_pct": row[idx["dreb_pct"]],
                    "reb_pct": row[idx["reb_pct"]],
                    # NBA.com returns E_TOV_PCT as percent (13.5); main file
                    # stores tov_pct as decimal (0.135) — scale by /100.
                    "tov_pct": row[idx["tov_pct"]] / 100.0 if row[idx["tov_pct"]] is not None else None,
                    "usg_pct": row[idx["usg_pct"]],
                    "pace": row[idx["pace"]],
                    "pie": row[idx["pie"]],
                }
            return out
    return {}


def main():
    print(f"Building per-team stat splits for {SEASON}...")

    # Pass 1: scan all player game logs, find multi-team players
    # splits[(pid, team_tricode)] = list of games
    split_players = defaultdict(lambda: defaultdict(list))  # pid -> {tricode: [games]}
    player_names = {}
    for gl_file in GAME_LOGS_DIR.glob(f"*-{SEASON}.json"):
        try:
            d = json.loads(gl_file.read_text())
        except Exception:
            continue
        games = d.get("games", [])
        tricodes = {g.get("team_tricode") for g in games if g.get("team_tricode")}
        if len(tricodes) <= 1:
            continue  # not traded — no split needed
        pid = d.get("player_id") or int(gl_file.stem.split("-")[0])
        player_names[pid] = d.get("player_name") or f"Player {pid}"
        for g in games:
            tc = g.get("team_tricode")
            if tc:
                split_players[pid][tc].append(g)

    print(f"  Found {len(split_players)} multi-team players")

    # Pass 2: load team_rosters for tricode→team_id and team_name
    try:
        rosters = json.loads(TEAM_ROSTERS.read_text())
    except FileNotFoundError:
        print(f"  [ERROR] {TEAM_ROSTERS} not found — need rosters for team_id mapping")
        return
    tricode_to_meta = {}
    for team_id, info in rosters.get("teams", {}).items():
        tc = info.get("tricode")
        if tc:
            tricode_to_meta[tc] = {
                "team_id": int(team_id),
                "team_tricode": tc,
                "team_name": info.get("name", tc),
            }

    # Pass 3: build one file per team
    # For each team, list only the traded players who played for it
    team_splits = defaultdict(list)  # team_id -> [entry dict]
    for pid, team_games in split_players.items():
        name = player_names[pid]
        for tc, games in team_games.items():
            meta = tricode_to_meta.get(tc)
            if not meta:
                continue  # unknown tricode (shouldn't happen for the 30 NBA teams)
            agg = _aggregate_team_games(games)
            if agg is None:
                continue
            entry = {
                "player_id": pid,
                "name": name,
                "team_id": meta["team_id"],
                "team_tricode": tc,
                "is_split": True,
                **agg,
            }
            team_splits[meta["team_id"]].append(entry)

    # Pass 3b: enrich each team's entries with Advanced fields from
    # the TeamPlayerDashboard fetches (see fetch_team_advanced_splits.py).
    # Those are already team-filtered, so per-team splits land naturally.
    for team_id, entries in team_splits.items():
        adv_by_pid = _load_team_advanced(team_id)
        for e in entries:
            adv = adv_by_pid.get(e["player_id"])
            if adv:
                # Keep game-log-derived ts_pct / efg_pct (slightly more
                # accurate from raw totals) and overwrite only the fields
                # that need NBA.com's possession-based math.
                e.update({k: v for k, v in adv.items() if k not in ("ts_pct", "efg_pct")})

    # Write one file per team (only teams that have splits)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    written = 0
    for team_id, entries in team_splits.items():
        meta = next((m for m in tricode_to_meta.values() if m["team_id"] == team_id), None)
        if not meta:
            continue
        out = {
            "season": SEASON,
            "updated": now,
            "team_id": team_id,
            "team_tricode": meta["team_tricode"],
            "team_name": meta["team_name"],
            "split_players": sorted(entries, key=lambda e: -e.get("mpg", 0)),
        }
        out_path = OUT_DIR / f"team_player_stats_splits-{team_id}-{SEASON}.json"
        out_path.write_text(json.dumps(out, separators=(",", ":")))
        written += 1
        print(f"  {meta['team_tricode']}: {len(entries)} split player(s)")

    print(f"Wrote {written} team split files")


if __name__ == "__main__":
    main()
