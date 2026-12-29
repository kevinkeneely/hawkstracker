"""
Build per-team game-log files for the Trends page.

Input source (as of Dec 5, 2026): per-game boxscores from the league-wide
box score pipeline (fetch_league_boxscores.py uploads to Cloudflare R2).
The pipeline.league_box_cache helper downloads any missing boxscore to
data/raw/league_boxscores/ on first touch and reads from disk thereafter.

Previously (pre-Dec-5) this transform read the thin backtest extract at
data/backtest/league_player_game_logs-<SEASON>.json and produced slim
per-team files (basic box stats only) to feed BoxScorePage's opp-player
projection table. The new version produces a RICH per-team file matching
transform_game_logs.py's Hawks output shape — same fields, same nesting —
so a single TrendsPage.jsx component can render any team uniformly.

BoxScorePage's consumer still works because the new player-game shape is
a superset of the old one (same field names, more fields).

Reads:
  app/public/league_schedule-<SEASON>.json           (all 30 teams' schedules)
  Boxscores via pipeline.league_box_cache:
    data/raw/league_boxscores/<gid>.json             (traditional)
    data/raw/league_boxscores/<gid>-advanced.json    (advanced, V3 nested)

Writes:
  app/public/team_game_logs/<team_id>-<SEASON>.json  (30 files)

Shape (matches transform_game_logs.py Hawks output, with added team metadata):
  {
    "season": "...",
    "team_id": <int>,
    "team_tricode": "...",
    "team_name": "...",
    "generated_at": "...",
    "team": { "games": [ { per-game entry }, ... ] },
    "players": [
      { "id", "name", "games": [ { per-game entry }, ... ] },
      ...
    ]
  }

Per-game fields match the Hawks transform exactly:
  game_id, date, opp_tricode, home_away, won,
  min, pts, reb, ast, tov, fgm, fga, fg_pct, fg3m, fg3a, fg3_pct, ftm, fta, ft_pct,
  stl, blk, efg_pct, ts_pct, net_rating, off_rating, def_rating,
  ast_pct, oreb_pct, tov_pct, stl_pct, blk_pct, poss,
  opp_poss, opp_fga_2pt, team_min  (denominators for frontend aggregation)

Pipeline position: scripts/daily-refresh.sh runs this after
fetch_league_boxscores.py (line 209 vs line 266), so R2 is always fresh
by the time we're reading from the cache.

DNPs are skipped per-game — the frontend handles gaps naturally.
Exhibition/preseason games (game_id prefix "001") and non-final games
(status_code != 3) are excluded.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from pipeline.config import SEASON
from pipeline.league_box_cache import load as load_box

SCHEDULE_PATH = Path(f"app/public/league_schedule-{SEASON}.json")
OUT_DIR = Path("app/public/team_game_logs")

# The 30 real NBA team IDs; the league schedule also contains a 31st
# exhibition/preseason bucket (team_id ~50015) that we exclude. Matches
# the filter in fetch_league_boxscores.py.
NBA_TEAM_IDS = frozenset(str(tid) for tid in range(1610612737, 1610612767))


# ---------------------------------------------------------------------------
# Scalar helpers (copied verbatim from transform_game_logs.py so this file
# stands on its own; if they ever diverge from the Hawks transform's copies
# the two outputs will stop being comparable)
# ---------------------------------------------------------------------------
def _pct_from_ratio(v):
    """V3's turnoverRatio is percentage-scaled (14.1 == 14.1%). Store as
    a decimal (0.141) to match the other percentage stats."""
    return v / 100 if v is not None else None


def _mmss_to_min(s):
    """NBA.com MIN is 'MM:SS' or 'MM.SS' or 'MM' — turn into a float."""
    if s is None or s == "":
        return None
    s = str(s)
    if ":" in s:
        m, sec = s.split(":")
        return round(int(m) + int(sec) / 60, 2)
    try:
        return round(float(s), 2)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Boxscore extraction (take an already-loaded dict so one game's boxscores
# are read from disk exactly once even though we extract both teams)
# ---------------------------------------------------------------------------
def _extract_traditional(d, team_id):
    """Return (team_row, opp_row, {player_id: player_row}) from a pre-loaded
    traditional v2 boxscore dict, scoped to `team_id`'s perspective."""
    player_rs = next(rs for rs in d["resultSets"] if rs["name"] == "PlayerStats")
    team_rs   = next(rs for rs in d["resultSets"] if rs["name"] == "TeamStats")
    ph = player_rs["headers"]
    th = team_rs["headers"]

    players = {}
    for row in player_rs["rowSet"]:
        if row[ph.index("TEAM_ID")] != team_id:
            continue
        # Skip DNPs
        if row[ph.index("COMMENT")] and "DNP" in row[ph.index("COMMENT")].upper():
            continue
        if row[ph.index("MIN")] in (None, "", "0:00"):
            continue
        players[row[ph.index("PLAYER_ID")]] = {h: row[i] for i, h in enumerate(ph)}

    team = None
    opp = None
    for row in team_rs["rowSet"]:
        obj = {h: row[i] for i, h in enumerate(th)}
        if row[th.index("TEAM_ID")] == team_id:
            team = obj
        else:
            opp = obj
    return team, opp, players


def _extract_advanced(d, team_id):
    """Return (team_adv, opp_adv, {player_id: player_adv}) from a pre-loaded
    advanced v3 boxscore dict, scoped to `team_id`'s perspective.

    V3 nested shape:
      d['boxScoreAdvanced']['homeTeam' | 'awayTeam']['players'][...]
      each side object also has top-level 'statistics' for the team row.
    """
    bsa = d.get("boxScoreAdvanced")
    if not bsa:
        return None, None, {}
    team = None
    opp = None
    players = {}
    for side in ("homeTeam", "awayTeam"):
        side_obj = bsa.get(side, {})
        side_team_stats = side_obj.get("statistics", {})
        if side_obj.get("teamId") == team_id:
            for pl in side_obj.get("players", []):
                pid = pl.get("personId")
                if pid is None:
                    continue
                players[pid] = pl.get("statistics", {})
            team = side_team_stats
        else:
            opp = side_team_stats
    return team, opp, players


# ---------------------------------------------------------------------------
# Per-game entry builders (mirror transform_game_logs.py exactly;
# sched_entry is the own-team bucket entry so opp_tricode / home_away /
# team_score / opp_score are already team-relative)
# ---------------------------------------------------------------------------
def _player_game_entry(sched_entry, trad_row, adv_row, opp_poss, opp_fga_2pt, team_min):
    """Flatten one game's traditional + advanced rows into one entry.

    opp_poss, opp_fga_2pt, team_min are the per-game team-level denominators
    STL%/BLK% need (basketball-reference formulas)."""
    if trad_row is None:
        return None
    mp = _mmss_to_min(trad_row.get("MIN"))
    stl = trad_row.get("STL")
    blk = trad_row.get("BLK")
    stl_pct = None
    blk_pct = None
    if mp and mp > 0 and team_min and team_min > 0:
        if stl is not None and opp_poss and opp_poss > 0:
            stl_pct = (stl * (team_min / 5)) / (mp * opp_poss)
        if blk is not None and opp_fga_2pt and opp_fga_2pt > 0:
            blk_pct = (blk * (team_min / 5)) / (mp * opp_fga_2pt)
    return {
        "game_id":     sched_entry["game_id"],
        "date":        sched_entry["date"],
        "opp_tricode": sched_entry["opp_tricode"],
        "home_away":   sched_entry["home_away"],
        "won":         (sched_entry.get("team_score") or 0) > (sched_entry.get("opp_score") or 0),
        "min":         mp,
        "pts":         trad_row.get("PTS"),
        "reb":         trad_row.get("REB"),
        "ast":         trad_row.get("AST"),
        "fgm":         trad_row.get("FGM"),
        "fga":         trad_row.get("FGA"),
        "fg_pct":      trad_row.get("FG_PCT"),
        "fg3m":        trad_row.get("FG3M"),
        "fg3a":        trad_row.get("FG3A"),
        "fg3_pct":     trad_row.get("FG3_PCT"),
        "ftm":         trad_row.get("FTM"),
        "fta":         trad_row.get("FTA"),
        "ft_pct":      trad_row.get("FT_PCT"),
        "stl":         stl,
        "blk":         blk,
        # V3 traditional field is "TO" not "TOV" — kept as "tov" in output
        # to match Hawks transform's naming (added Nov 18 for projections).
        "tov":         trad_row.get("TO"),
        "efg_pct":     (adv_row or {}).get("effectiveFieldGoalPercentage"),
        "ts_pct":      (adv_row or {}).get("trueShootingPercentage"),
        "net_rating":  (adv_row or {}).get("netRating"),
        "off_rating":  (adv_row or {}).get("offensiveRating"),
        "def_rating":  (adv_row or {}).get("defensiveRating"),
        "ast_pct":     (adv_row or {}).get("assistPercentage"),
        "oreb_pct":    (adv_row or {}).get("offensiveReboundPercentage"),
        "tov_pct":     _pct_from_ratio((adv_row or {}).get("turnoverRatio")),
        "stl_pct":     stl_pct,
        "blk_pct":     blk_pct,
        # Stored denominators let the frontend compute possession-weighted
        # season/window averages correctly (see transform_game_logs.py
        # for the long-form rationale).
        "opp_poss":    opp_poss,
        "opp_fga_2pt": opp_fga_2pt,
        "team_min":    team_min,
        "poss":        (adv_row or {}).get("possessions"),
    }


def _team_game_entry(sched_entry, trad_team, adv_team, opp_poss, opp_fga_2pt):
    """Team-level per-game entry for top-of-page team trends."""
    if trad_team is None:
        return None
    team_stl = trad_team.get("STL")
    team_blk = trad_team.get("BLK")
    stl_pct = team_stl / opp_poss if (team_stl is not None and opp_poss) else None
    blk_pct = team_blk / opp_fga_2pt if (team_blk is not None and opp_fga_2pt) else None
    return {
        "game_id":     sched_entry["game_id"],
        "date":        sched_entry["date"],
        "opp_tricode": sched_entry["opp_tricode"],
        "home_away":   sched_entry["home_away"],
        "won":         (sched_entry.get("team_score") or 0) > (sched_entry.get("opp_score") or 0),
        "pts_scored":  sched_entry.get("team_score"),
        "pts_allowed": sched_entry.get("opp_score"),
        "net_rating":  (adv_team or {}).get("netRating"),
        "off_rating":  (adv_team or {}).get("offensiveRating"),
        "def_rating":  (adv_team or {}).get("defensiveRating"),
        "pace":        (adv_team or {}).get("pace"),
        "ts_pct":      (adv_team or {}).get("trueShootingPercentage"),
        "efg_pct":     (adv_team or {}).get("effectiveFieldGoalPercentage"),
        "oreb_pct":    (adv_team or {}).get("offensiveReboundPercentage"),
        "tov_pct":     _pct_from_ratio((adv_team or {}).get("turnoverRatio")),
        "ast_pct":     (adv_team or {}).get("assistPercentage"),
        "stl_pct":     stl_pct,
        "blk_pct":     blk_pct,
        "poss":        (adv_team or {}).get("possessions"),
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def run(season: str = SEASON) -> None:
    # Resolve schedule path from the season arg, not the module-level constant
    # (which hardcodes config.SEASON and breaks for historical seasons).
    schedule_path = Path(f"app/public/league_schedule-{season}.json")
    if not schedule_path.exists():
        raise FileNotFoundError(f"{schedule_path} missing")
    schedule = json.loads(schedule_path.read_text())
    schedules_by_team = schedule.get("schedules_by_team", {})

    # Build: (team_id_int, game_id) -> own-perspective schedule entry
    # (so opp_tricode / home_away / team_score / opp_score flip per team)
    sched_by_tg: dict[tuple[int, str], dict] = {}
    team_meta: dict[int, dict] = {}
    for team_id_str, bucket in schedules_by_team.items():
        if team_id_str not in NBA_TEAM_IDS:
            continue
        tid = int(team_id_str)
        team_meta[tid] = {
            "team_tricode": bucket.get("team_tricode"),
            "team_name":    bucket.get("team_name"),
        }
        for g in bucket.get("games", []):
            if g.get("status_code") != 3:
                continue
            gid = g.get("game_id", "")
            if not gid or gid.startswith("001"):
                continue  # drop preseason
            sched_by_tg[(tid, gid)] = g

    played_gids = sorted({gid for (_, gid) in sched_by_tg.keys()})
    print(
        f"[team-game-logs] {len(played_gids)} unique played games "
        f"across {len(team_meta)} teams"
    )

    # Per-team accumulators
    team_games_by_team: dict[int, list] = defaultdict(list)
    players_by_team: dict[int, dict] = defaultdict(dict)

    # One pass over unique games; each pass fans out into both teams.
    for i, gid in enumerate(played_gids, 1):
        if i % 50 == 0:
            print(f"[team-game-logs] processing game {i}/{len(played_gids)}")
        try:
            trad_raw = load_box(gid, "")
            adv_raw  = load_box(gid, "-advanced")
        except Exception as e:
            print(f"[team-game-logs] WARN: could not load boxscores for {gid}: {e}")
            continue

        # Which two teams are in this game? Read from traditional TeamStats.
        try:
            team_rs = next(rs for rs in trad_raw["resultSets"] if rs["name"] == "TeamStats")
            tid_idx = team_rs["headers"].index("TEAM_ID")
            team_ids_in_game = [row[tid_idx] for row in team_rs["rowSet"]]
        except (StopIteration, ValueError, KeyError) as e:
            print(f"[team-game-logs] WARN: unexpected traditional shape in {gid}: {e}")
            continue

        for tid in team_ids_in_game:
            if (tid, gid) not in sched_by_tg:
                # Game not in this team's schedule bucket — unexpected for a
                # real NBA game but guard anyway (e.g. a mid-season bucket
                # change). Skip rather than fabricate an entry.
                continue
            sched_entry = sched_by_tg[(tid, gid)]

            trad_team, trad_opp, trad_players = _extract_traditional(trad_raw, tid)
            adv_team,  adv_opp,  adv_players  = _extract_advanced(adv_raw, tid)

            # Denominators for STL%/BLK% (BR formulas)
            opp_poss = (adv_opp or {}).get("possessions")
            opp_fga  = (trad_opp or {}).get("FGA")  if trad_opp else None
            opp_fg3a = (trad_opp or {}).get("FG3A") if trad_opp else None
            opp_fga_2pt = (opp_fga - opp_fg3a) if (opp_fga is not None and opp_fg3a is not None) else None
            team_min = _mmss_to_min((trad_team or {}).get("MIN")) if trad_team else None

            tg = _team_game_entry(sched_entry, trad_team, adv_team, opp_poss, opp_fga_2pt)
            if tg is not None:
                team_games_by_team[tid].append(tg)

            for pid, trad_row in trad_players.items():
                entry = _player_game_entry(
                    sched_entry, trad_row, adv_players.get(pid),
                    opp_poss, opp_fga_2pt, team_min,
                )
                if entry is None:
                    continue
                if pid not in players_by_team[tid]:
                    players_by_team[tid][pid] = {
                        "id": pid,
                        "name": trad_row.get("PLAYER_NAME"),
                        "games": [],
                    }
                players_by_team[tid][pid]["games"].append(entry)

    # Write one file per team
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for tid, meta in team_meta.items():
        tg_list = sorted(
            team_games_by_team.get(tid, []),
            key=lambda g: (g["date"], g["game_id"]),
        )
        pmap = players_by_team.get(tid, {})
        for pdata in pmap.values():
            pdata["games"].sort(key=lambda g: (g["date"], g["game_id"]))
        # Most-featured first (matches Hawks transform's player ordering)
        player_list = sorted(pmap.values(), key=lambda p: -len(p["games"]))
        out = {
            "season": season,
            "team_id": tid,
            "team_tricode": meta["team_tricode"],
            "team_name":    meta["team_name"],
            "generated_at": generated_at,
            "team":    {"games": tg_list},
            "players": player_list,
        }
        out_path = OUT_DIR / f"{tid}-{season}.json"
        out_path.write_text(json.dumps(out, separators=(",", ":")))

    total_team_games   = sum(len(gs) for gs in team_games_by_team.values())
    total_player_games = sum(
        sum(len(p["games"]) for p in pmap.values())
        for pmap in players_by_team.values()
    )
    print(
        f"[team-game-logs] wrote {len(team_meta)} files to "
        f"{OUT_DIR}/*-{season}.json ({total_team_games} team-games, "
        f"{total_player_games} player-games)"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", default=SEASON)
    args = parser.parse_args()
    run(args.season)
