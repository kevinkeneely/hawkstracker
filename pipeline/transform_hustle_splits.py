"""
Per-team hustle splits for mid-season-traded players.

post-launch-followups #47 — Commit 1 (Hustle scope, Dec 22, 2026).

Problem: /hustle/<team_id>-<SEASON>.json files store a player's
full-season hustle stats keyed to their CURRENT team only. For a
traded player like Trae Young (ATL→WAS 2025-26), his entry in WAS's
hustle file shows 15 games (full season) of hustle, not 5 games
(WAS only). His entry doesn't exist at all in ATL's hustle file.

Fix: for each multi-team player, read per-game boxScoreHustle from
R2 (uploaded by fetch_league_boxscores.py from #36), aggregate per
(player, team), and write a parallel splits file:
  app/public/hustle_splits/<team_id>-<SEASON>.json

The HustleTab component merges split entries over the full-season
entries for traded players only (matches the #42/#46 pattern for
Traditional + Advanced splits).

Rate-limit cost: R2 reads are essentially free, ~1,500 reads total
across both seasons, parallelized for speed.

Scope boundaries:
  - Hustle only (fully derivable from boxScoreHustle)
  - Defense/shooting/playmaking tracking require the per-player
    tracking endpoints which don't support per-team splits for
    traded players (PlayerDashPtShots with team_id=WAS for a
    traded player returns full-season GP). See followup #48 for
    the partial coverage available from player-track box scores.
"""

import json
import os
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path


SEASON = os.environ.get("HAWKSTRACKER_SEASON", "2026-27")

GAME_LOGS_DIR = Path("app/public/player_game_logs")
TEAM_ROSTERS = Path(f"app/public/team_rosters-{SEASON}.json")
OUT_DIR = Path("app/public/hustle_splits")
R2_BASE = "https://pub-1576a7e81e164bd5bf0379f1754125c8.r2.dev/boxscores"

# Field mapping from boxScoreHustle.statistics → aggregated per-team schema
# (matches the nested shape used in /hustle/<team_id>.json files)
FIELD_MAP = {
    "contested_shots": "contestedShots",
    "contested_shots_2pt": "contestedShots2pt",
    "contested_shots_3pt": "contestedShots3pt",
    "deflections": "deflections",
    "charges_drawn": "chargesDrawn",
    "screen_assists": "screenAssists",
    "screen_ast_pts": "screenAssistPoints",
    "loose_balls_recovered": "looseBallsRecoveredTotal",
    "box_outs": "boxOuts",
}
# Box-out percentages are computed differently (ratios from totals)
# so they're handled in _aggregate() rather than listed here.


def _fetch_boxscore(game_id):
    """Fetch boxScoreHustle for one game from R2. Returns parsed JSON or None."""
    url = f"{R2_BASE}/{game_id}-hustle.json"
    req = urllib.request.Request(url, headers={"User-Agent": "hawkstracker-pipeline"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())
    except Exception:
        return None


def _extract_player_hustle(box, player_id):
    """Extract the given player's hustle statistics dict from a boxScoreHustle
    response. Returns None if player not in box score."""
    bsh = (box or {}).get("boxScoreHustle", {})
    for team_key in ("homeTeam", "awayTeam"):
        team = bsh.get(team_key, {})
        for p in team.get("players", []):
            if p.get("personId") == player_id:
                return p.get("statistics")
    return None


def _aggregate(stats_list):
    """
    stats_list is a list of per-game boxScoreHustle statistics dicts for
    ONE player with ONE team. Returns the nested {metric: {value, (no pctile)}}
    structure that /hustle files use. pctile intentionally left out — per-team
    split pctiles against a league pool would be a tortured comparison.
    """
    gp = len(stats_list)
    if gp == 0:
        return None

    totals = {our_name: 0 for our_name in FIELD_MAP}
    off_boxouts = 0
    def_boxouts = 0
    for s in stats_list:
        for our_name, src_name in FIELD_MAP.items():
            v = s.get(src_name)
            if v is not None:
                totals[our_name] += v
        off_boxouts += s.get("offensiveBoxOuts") or 0
        def_boxouts += s.get("defensiveBoxOuts") or 0

    # Per-game averages (hustle file convention is per-game, not totals)
    out = {}
    for our_name, total in totals.items():
        out[our_name] = {"value": round(total / gp, 2)}

    # Box-out off/def percentages — ratio of totals
    tot_bo = totals["box_outs"]
    if tot_bo > 0:
        out["pct_box_outs_off"] = {"value": round(off_boxouts / tot_bo, 3)}
        out["pct_box_outs_def"] = {"value": round(def_boxouts / tot_bo, 3)}
    else:
        out["pct_box_outs_off"] = {"value": 0}
        out["pct_box_outs_def"] = {"value": 0}

    return out


def main():
    print(f"Building per-team hustle splits for {SEASON}...")

    # Pass 1: find multi-team players + their per-team game_id lists
    traded = defaultdict(lambda: defaultdict(list))  # pid -> {tricode: [game_ids]}
    player_names = {}
    player_minutes = defaultdict(lambda: defaultdict(float))  # pid -> {tc: total_min}
    player_gp = defaultdict(lambda: defaultdict(int))
    for gl_file in GAME_LOGS_DIR.glob(f"*-{SEASON}.json"):
        try:
            d = json.loads(gl_file.read_text())
        except Exception:
            continue
        games = d.get("games", [])
        tricodes = {g.get("team_tricode") for g in games if g.get("team_tricode")}
        if len(tricodes) <= 1:
            continue
        pid = d.get("player_id") or int(gl_file.stem.split("-")[0])
        player_names[pid] = d.get("player_name") or f"Player {pid}"
        for g in games:
            tc = g.get("team_tricode")
            gid = g.get("game_id")
            if tc and gid:
                traded[pid][tc].append(gid)
                player_gp[pid][tc] += 1
                mn = g.get("min") or 0
                player_minutes[pid][tc] += float(mn) if isinstance(mn, (int, float)) else 0
    print(f"  Found {len(traded)} multi-team players")

    # Pass 2: load team_rosters for tricode→team_id mapping
    try:
        rosters = json.loads(TEAM_ROSTERS.read_text())
    except FileNotFoundError:
        print(f"  [ERROR] {TEAM_ROSTERS} not found")
        return
    tricode_to_meta = {}
    for tid, info in rosters.get("teams", {}).items():
        tc = info.get("tricode")
        if tc:
            tricode_to_meta[tc] = {
                "team_id": int(tid),
                "team_tricode": tc,
                "team_abbr": tc,
            }

    # Pass 3: collect ALL unique game_ids to fetch, parallel-fetch all at once
    all_game_ids = set()
    for team_gids in traded.values():
        for gids in team_gids.values():
            all_game_ids.update(gids)
    print(f"  Fetching {len(all_game_ids)} box scores from R2...")

    box_cache = {}
    with ThreadPoolExecutor(max_workers=20) as ex:
        futures = {ex.submit(_fetch_boxscore, gid): gid for gid in all_game_ids}
        done = 0
        for fut in as_completed(futures):
            gid = futures[fut]
            box_cache[gid] = fut.result()
            done += 1
            if done % 100 == 0:
                print(f"    fetched {done}/{len(all_game_ids)}")

    missing = sum(1 for v in box_cache.values() if v is None)
    if missing:
        print(f"  [warn] {missing} box scores returned None (404 or network)")

    # Pass 4: aggregate per (team, player) and build output
    team_splits = defaultdict(list)  # team_id -> [entry]
    for pid, team_games in traded.items():
        name = player_names[pid]
        for tc, gids in team_games.items():
            meta = tricode_to_meta.get(tc)
            if not meta:
                continue
            stats_list = [
                _extract_player_hustle(box_cache.get(gid), pid)
                for gid in gids
            ]
            stats_list = [s for s in stats_list if s is not None]
            if not stats_list:
                continue
            hustle_agg = _aggregate(stats_list)
            if not hustle_agg:
                continue
            mins = player_minutes[pid][tc]
            gp_count = player_gp[pid][tc]
            entry = {
                "id": pid,
                "name": name,
                "gp": gp_count,
                "mpg": round(mins / gp_count, 2) if gp_count else 0,
                "hustle": hustle_agg,
                "is_split": True,
            }
            team_splits[meta["team_id"]].append(entry)

    # Pass 5: write per-team split files
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    written = 0
    for team_id, entries in team_splits.items():
        meta = next((m for m in tricode_to_meta.values() if m["team_id"] == team_id), None)
        if not meta:
            continue
        out = {
            "season": SEASON,
            "team_id": team_id,
            "team_abbr": meta["team_abbr"],
            "generated_at": now,
            "split_players": sorted(entries, key=lambda e: -e.get("mpg", 0)),
        }
        out_path = OUT_DIR / f"{team_id}-{SEASON}.json"
        out_path.write_text(json.dumps(out, separators=(",", ":")))
        written += 1
        print(f"  {meta['team_tricode']}: {len(entries)} player(s)")

    print(f"Wrote {written} hustle_splits files")


if __name__ == "__main__":
    main()
