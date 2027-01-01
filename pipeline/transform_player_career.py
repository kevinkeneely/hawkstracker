"""
Transform per-player career-stat raw files into career totals + personal
bests, merged onto each player in hawksData-<SEASON>.json under the key
`career`. Used by B3 (milestone tracker) on the Insights tab.

Reads the newest `career_<player_id>_<date>.json` for each Hawks player
from data/raw/<SEASON>/ (written by fetch_player_career.py).

Shape merged into each player object:
    career: {
        totals: { pts, reb, ast, stl, blk, fg3m, fgm, fga, ftm, fta, tov,
                  fg3a, gp, min },
            # LIFETIME totals across every franchise the player has
            # played for. Used for round-number milestones (10k career PTS)
            # and the personal-best comparison below.
        hawks_totals: { pts, reb, ast, stl, blk, fg3m, fgm, fga, ftm, fta,
                        tov, fg3a, gp, min },
            # HAWKS-ONLY totals, aggregated from SeasonTotalsRegularSeason
            # rows where TEAM_ABBREVIATION == 'ATL'. Used for franchise
            # all-time rank comparisons — the right denominator for "is
            # <player> top-10 Hawks all-time in <stat>".
        best_season: {
            pts: { value, season },     # e.g. 2135, "2022-23"
            ...
        },
        seasons_played: int,            # distinct SEASON_IDs in regular season
        seasons: [                      # per-season breakdowns for the
            {                           # Career Comparison view (Nov 26)
                season: "2022-23",
                team: "NOP",            # "NOP/ATL" for mid-season trades
                age: 20,
                gp: 59, min: 17.7,      # per game
                pts: 3.9, reb: 3.1, oreb: 1.0, dreb: 2.1,
                ast: 1.5, stl: 1.2, blk: 0.3, tov: 0.9,
                fg_pct: 0.418, fg3_pct: 0.314, ft_pct: 0.750,
                ts_pct: 0.478, efg_pct: 0.433,
            },
            ...  # one per season, chronological (oldest → newest)
        ],
    }

Nov 21: added hawks_totals for franchise all-time rank comparisons.
Nov 26: added per-season `seasons` array for the Career Comparison view.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from pipeline.config import (
    SEASON,
    RAW_DATA_DIR,
    HAWKS_DATA_FILENAME,
)

# Phase 1 of the league-wide pivot (Dec 2 2026): per-player career files
# for all ~485 league players. See claude/league-wide-pivot-plan.md.
PER_PLAYER_DIR = Path("app/public") / "careers"

# NBA.com column names in SeasonTotalsRegularSeason (positional index in rowSet)
# All of these also appear in CareerTotalsRegularSeason with the same name.
STAT_COLS = {
    "pts":  "PTS",
    "reb":  "REB",
    "ast":  "AST",
    "stl":  "STL",
    "blk":  "BLK",
    "fg3m": "FG3M",
    "fg3a": "FG3A",
    "fgm":  "FGM",
    "fga":  "FGA",
    "ftm":  "FTM",
    "fta":  "FTA",
    "tov":  "TOV",
    "gp":   "GP",
    "min":  "MIN",
}

# Which stats get a "best single-season" entry. gp / min / fga / fg3a / fta
# are context, not milestone-worthy on their own; tov best season is a dubious
# honor; rate-stat milestones are computed elsewhere from leaderboard data.
BEST_SEASON_STATS = ("pts", "reb", "ast", "stl", "blk", "fg3m", "fgm", "ftm")


# ─────────── Historical league pools (for Career Comparison percentiles) ───────────
# Built from data/raw/historical/<season>/league_base.json files written by
# pipeline/fetch_league_historical.py. One file per past season; frozen once
# written. We load them once per run() invocation and reuse across all players.
# The current season (SEASON) is NOT fetched here — the frontend pulls the
# player's existing current-season percentiles from the main hawksData record
# (Decision 2a — keeps current-season numbers consistent across the site).

HISTORICAL_POOL_DIR = Path("data/raw/historical")

# Stats that get percentile-ranked in the career view. invert=True means
# lower value is better (TOV). GP and MPG are context, not performance,
# so they don't get a percentile.
PCTILE_SPEC = {
    "pts":     False,
    "reb":     False,
    "ast":     False,
    "stl":     False,
    "blk":     False,
    "tov":     True,     # lower = better → inverted
    "fg_pct":  False,
    "fg3_pct": False,
    "ft_pct":  False,
    "ts_pct":  False,
    "efg_pct": False,
}

# Minimum TOTAL minutes to qualify for a historical season pool. 500 total
# minutes is the standard full-season floor used by NBA.com-adjacent sites.
# PlayerCareerStats returns per-game MIN, so we multiply back: gp × mpg.
HISTORICAL_MIN_TOTAL = 500


def _load_historical_pool(season):
    """Load the league pool for one past season and return a list of qualified
    players, each represented as a dict of {stat: value} for the stats in
    PCTILE_SPEC. Returns None if the season's cached file is missing — the
    caller should skip percentile computation for that season rather than
    crashing. Derived TS% and eFG% are computed here so they're apples-to-
    apples with the career data (which does the same)."""
    fp = HISTORICAL_POOL_DIR / season / "league_base.json"
    if not fp.exists():
        return None

    with open(fp) as f:
        data = json.load(f)

    rs_list = data.get("resultSets", [])
    if not rs_list:
        return None
    rs = rs_list[0]
    headers = rs.get("headers", [])
    rows = rs.get("rowSet", [])
    if not headers or not rows:
        return None

    need = ["GP", "MIN", "PTS", "REB", "AST", "STL", "BLK", "TOV",
            "FGM", "FGA", "FG_PCT", "FG3M", "FG3A", "FG3_PCT",
            "FTM", "FTA", "FT_PCT"]
    idx = {col: headers.index(col) for col in need if col in headers}

    pool = []
    for row in rows:
        gp = row[idx["GP"]] or 0
        mpg = row[idx["MIN"]] or 0
        if gp * mpg < HISTORICAL_MIN_TOTAL:
            continue

        # Per-game values straight from the response
        fga  = row[idx["FGA"]]  or 0
        fta  = row[idx["FTA"]]  or 0
        fgm  = row[idx["FGM"]]  or 0
        fg3m = row[idx["FG3M"]] or 0
        pts  = row[idx["PTS"]]  or 0

        # Derived shooting splits — same formulas as _season_breakdowns.
        ts_denom = 2 * (fga + 0.44 * fta)
        ts_pct = (pts / ts_denom) if ts_denom > 0 else None
        efg_pct = ((fgm + 0.5 * fg3m) / fga) if fga > 0 else None

        pool.append({
            "pts":     pts,
            "reb":     row[idx["REB"]] or 0,
            "ast":     row[idx["AST"]] or 0,
            "stl":     row[idx["STL"]] or 0,
            "blk":     row[idx["BLK"]] or 0,
            "tov":     row[idx["TOV"]] or 0,
            "fg_pct":  row[idx["FG_PCT"]],
            "fg3_pct": row[idx["FG3_PCT"]],
            "ft_pct":  row[idx["FT_PCT"]],
            "ts_pct":  ts_pct,
            "efg_pct": efg_pct,
        })
    return pool


def _percentile(value, pool_values, invert=False):
    """Standard percentile rank — share of pool strictly below (or above, if
    inverted) the given value, as a 0-1 decimal. The 0-1 scale matches the
    convention used by the rest of hawksData.json for existing _pctile fields
    (frontend expects to multiply by 100 for display). Returns None when
    value is None or the pool is empty."""
    if value is None or not pool_values:
        return None
    n = len(pool_values)
    if invert:
        rank = sum(1 for v in pool_values if v is not None and v > value)
    else:
        rank = sum(1 for v in pool_values if v is not None and v < value)
    return round(rank / n, 4)


# ═══════════════════ Advanced career pool (Nov 26 #29) ═══════════════════
# Stats that light up the Career Comparison > Advanced tab, mirroring the
# Player Stats > Advanced Overall Efficiency section exactly. Each stat's
# invert flag determines whether lower = better (TOV% only).
#
# Historical sources per past season:
#   league_base.json      — per-player PTS/REB/AST/STL/BLK/FGA/FTA/TEAM_ID/MIN/GP
#   league_advanced.json  — per-player REB%/AST%/TM_TOV%/EFG%/TS%/USG% (NBA.com direct)
#   team_base.json        — per-team TmMP (for STL%/BLK% formula)
#   team_opponent.json    — per-team OppFGA/OppFG3A/OppFTA/OppOREB/OppTOV (formula)
#
# Formulas (Basketball Reference convention; see transform_defensive_rates.py):
#   OppPoss = OppFGA + 0.4*OppFTA - 1.07*(OppOREB/(OppOREB+TmDREB))*(OppFGA-OppFGM) + OppTOV
#   STL% = 100 * STL * TmMP / (MP * OppPoss)
#   BLK% = 100 * BLK * TmMP / (MP * (OppFGA - OppFG3A))
#   FTr  = FTA / FGA

ADV_PCTILE_SPEC = {
    "reb_pct":  False,
    "ast_pct":  False,
    "stl_pct":  False,
    "blk_pct":  False,
    "tov_pct":  True,    # lower = better (fewer turnovers per possession)
    "efg_pct":  False,
    "ts_pct":   False,
    "fta_rate": False,
}


def _load_team_pools(season):
    """Load team_base + team_opponent for a past season and return a dict
    keyed by TEAM_ID with the formula inputs:
      { team_id: {tm_mp, tm_dreb, opp_fga, opp_fgm, opp_fg3a, opp_fta,
                  opp_oreb, opp_tov, opp_poss} }
    All values are per-game. Returns None if either file is missing."""
    base_fp = HISTORICAL_POOL_DIR / season / "team_base.json"
    opp_fp  = HISTORICAL_POOL_DIR / season / "team_opponent.json"
    if not base_fp.exists() or not opp_fp.exists():
        return None

    def _rows(fp):
        with open(fp) as f:
            d = json.load(f)
        rs_list = d.get("resultSets", [])
        if not rs_list:
            return None, None
        rs = rs_list[0]
        return rs.get("headers", []), rs.get("rowSet", [])

    bh, br = _rows(base_fp)
    oh, or_ = _rows(opp_fp)
    if not bh or not oh:
        return None

    bi = {name: bh.index(name) for name in ["TEAM_ID", "MIN", "DREB"] if name in bh}
    oi_names = ["TEAM_ID", "OPP_FGA", "OPP_FGM", "OPP_FG3A", "OPP_FTA", "OPP_OREB", "OPP_TOV"]
    oi = {name: oh.index(name) for name in oi_names if name in oh}

    # Build per-team base lookup
    base_by_team = {}
    for row in br:
        tid = row[bi["TEAM_ID"]]
        base_by_team[tid] = {
            "tm_mp":   row[bi["MIN"]]   or 0,  # already per-game (team MPG)
            "tm_dreb": row[bi["DREB"]]  or 0,
        }

    # Build the full pool by joining opp into base; compute OppPoss once.
    pool = {}
    for row in or_:
        tid = row[oi["TEAM_ID"]]
        if tid not in base_by_team:
            continue
        opp_fga  = row[oi["OPP_FGA"]]  or 0
        opp_fgm  = row[oi["OPP_FGM"]]  or 0
        opp_fg3a = row[oi["OPP_FG3A"]] or 0
        opp_fta  = row[oi["OPP_FTA"]]  or 0
        opp_oreb = row[oi["OPP_OREB"]] or 0
        opp_tov  = row[oi["OPP_TOV"]]  or 0
        tm_dreb  = base_by_team[tid]["tm_dreb"]

        # OppPoss — Basketball Reference formula (per-game; units cancel downstream)
        oreb_total = opp_oreb + tm_dreb
        oreb_ratio = (opp_oreb / oreb_total) if oreb_total > 0 else 0
        opp_poss = opp_fga + 0.4 * opp_fta - 1.07 * oreb_ratio * (opp_fga - opp_fgm) + opp_tov

        pool[tid] = {
            "tm_mp":    base_by_team[tid]["tm_mp"],
            "opp_poss": opp_poss,
            "opp_fga":  opp_fga,
            "opp_fg3a": opp_fg3a,
        }
    return pool


def _load_advanced_career_pool(season):
    """Build the qualified-player pool for the Advanced career view for one
    past season. Combines league_base (STL/BLK/FGA/FTA/MIN/TEAM_ID), the
    league Advanced pool (direct REB%/AST%/TM_TOV%/EFG%/TS%), and team pools
    (for STL%/BLK% formula). Returns a list of {player_id, team_id, <8 stats>}
    dicts for players with >=500 total MIN. Returns None if any required
    pool file is missing."""
    base_fp = HISTORICAL_POOL_DIR / season / "league_base.json"
    adv_fp  = HISTORICAL_POOL_DIR / season / "league_advanced.json"
    if not base_fp.exists() or not adv_fp.exists():
        return None

    team_pool = _load_team_pools(season)
    if team_pool is None:
        return None

    with open(base_fp) as f:
        base_data = json.load(f)
    with open(adv_fp) as f:
        adv_data = json.load(f)

    base_rs = base_data["resultSets"][0]
    adv_rs = adv_data["resultSets"][0]
    bh, br = base_rs["headers"], base_rs["rowSet"]
    ah, ar = adv_rs["headers"], adv_rs["rowSet"]

    # Index advanced rows by player_id for lookup
    api = ah.index("PLAYER_ID")
    adv_by_pid = {row[api]: row for row in ar}

    # Column indices from base pool
    bi = {name: bh.index(name) for name in [
        "PLAYER_ID", "TEAM_ID", "GP", "MIN", "STL", "BLK",
        "FGA", "FTA",
    ] if name in bh}
    # Column indices from advanced pool
    ai = {name: ah.index(name) for name in [
        "REB_PCT", "AST_PCT", "TM_TOV_PCT", "EFG_PCT", "TS_PCT",
    ] if name in ah}

    pool = []
    for row in br:
        gp = row[bi["GP"]] or 0
        mpg = row[bi["MIN"]] or 0
        if gp * mpg < HISTORICAL_MIN_TOTAL:
            continue

        pid = row[bi["PLAYER_ID"]]
        tid = row[bi["TEAM_ID"]]

        adv_row = adv_by_pid.get(pid)
        if adv_row is None:
            continue  # player not in advanced pool (shouldn't happen but guard)
        team = team_pool.get(tid)
        if team is None:
            continue  # TEAM_ID = 0 (traded TOT row) — skip; the per-team rows
                      # for this player are handled separately above.

        stl = row[bi["STL"]] or 0
        blk = row[bi["BLK"]] or 0
        fga = row[bi["FGA"]] or 0
        fta = row[bi["FTA"]] or 0

        # STL% / BLK% formulas — BBR convention; per-game inputs, units cancel.
        stl_pct = (100 * stl * team["tm_mp"] / (mpg * team["opp_poss"])) if (mpg > 0 and team["opp_poss"] > 0) else None
        blk_denom = team["opp_fga"] - team["opp_fg3a"]
        blk_pct = (100 * blk * team["tm_mp"] / (mpg * blk_denom)) if (mpg > 0 and blk_denom > 0) else None
        # Store as 0-1 decimals to match the convention used for TS%/eFG%/etc.
        if stl_pct is not None:
            stl_pct = stl_pct / 100.0
        if blk_pct is not None:
            blk_pct = blk_pct / 100.0

        fta_rate = (fta / fga) if fga > 0 else None

        pool.append({
            "player_id": pid,
            "team_id":   tid,
            "reb_pct":   adv_row[ai["REB_PCT"]]    if "REB_PCT"    in ai else None,
            "ast_pct":   adv_row[ai["AST_PCT"]]    if "AST_PCT"    in ai else None,
            "stl_pct":   stl_pct,
            "blk_pct":   blk_pct,
            # NBA.com returns TM_TOV_PCT on percent scale (13.7 means 13.7%),
            # unlike REB_PCT/AST_PCT/TS_PCT/EFG_PCT which are decimals (0.083).
            # Normalize to decimal here so the frontend handles all _pct
            # fields the same way (multiply by 100 for display).
            "tov_pct":   (adv_row[ai["TM_TOV_PCT"]] / 100.0) if ("TM_TOV_PCT" in ai and adv_row[ai["TM_TOV_PCT"]] is not None) else None,
            "efg_pct":   adv_row[ai["EFG_PCT"]]    if "EFG_PCT"    in ai else None,
            "ts_pct":    adv_row[ai["TS_PCT"]]     if "TS_PCT"     in ai else None,
            "fta_rate":  fta_rate,
        })
    return pool


def _attach_advanced_percentiles(seasons, adv_pools, current_season):
    """For each past season entry in seasons, look up the player's row in
    the advanced career pool and attach <stat>_pctile fields for the 8
    Overall Efficiency stats. Uses the player_id from each entry? — not
    present; we pass it in alongside through the calling run()."""
    # NOTE: see run() — this is called per-player with a known player_id,
    # so we take it as an arg.
    raise NotImplementedError  # replaced below


# ═══════════════════ Hustle career pool (Nov 26 #29 part 2) ═══════════════════
# NBA.com started tracking hustle in 2015-16. Any Hawks career season before
# that renders as "n/a" on the Hustle tab rather than empty, so visitors can
# tell "stat didn't exist" apart from "player didn't qualify."
#
# Source per past season: data/raw/historical/<season>/league_hustle.json
# (from fetch_hustle_historical.py). One fetch per season gives us both the
# pool AND each Hawks player's row — unlike Advanced which needs base + adv +
# team pools joined.
#
# All 11 stats are "more is better" — none inverted. The column names use
# NBA.com's screaming-snake convention (CONTESTED_SHOTS); we normalize to
# lowercase to match the convention everywhere else in career.seasons.

HUSTLE_START_SEASON = "2015-16"  # before this, no hustle data exists at all

# Map NBA.com column name → our career.seasons field name. The 11 stats
# that the player profile's Hustle tab shows, in that same order.
HUSTLE_COLS = {
    "contested_shots":     "CONTESTED_SHOTS",
    "contested_shots_2pt": "CONTESTED_SHOTS_2PT",
    "contested_shots_3pt": "CONTESTED_SHOTS_3PT",
    "box_outs":            "BOX_OUTS",
    "pct_box_outs_off":    "PCT_BOX_OUTS_OFF",
    "pct_box_outs_def":    "PCT_BOX_OUTS_DEF",
    "screen_assists":      "SCREEN_ASSISTS",
    "screen_ast_pts":      "SCREEN_AST_PTS",
    "charges_drawn":       "CHARGES_DRAWN",
    "deflections":         "DEFLECTIONS",
    "loose_balls_recovered": "LOOSE_BALLS_RECOVERED",
}

# All hustle stats are more=better, so no inversion. Kept as a dict for
# parity with ADV_PCTILE_SPEC / PCTILE_SPEC and for future flexibility.
HUSTLE_PCTILE_SPEC = {k: False for k in HUSTLE_COLS}


def _load_historical_hustle_pool(season):
    """Load the hustle pool for one past season, filter to players with
    >=500 total MIN, return list of {player_id, team_id, <11 hustle stats>}.
    Returns None if the file doesn't exist (either not fetched, or pre-
    2015-16 which has no hustle data by definition)."""
    fp = HISTORICAL_POOL_DIR / season / "league_hustle.json"
    if not fp.exists():
        return None

    with open(fp) as f:
        data = json.load(f)

    rs_list = data.get("resultSets", [])
    if not rs_list:
        return None
    rs = rs_list[0]
    headers = rs.get("headers", [])
    rows = rs.get("rowSet", [])
    if not headers or not rows:
        return None

    # The hustle endpoint uses 'G' not 'GP' for games — handle both.
    gp_col = "G" if "G" in headers else "GP"
    required_cols = ["PLAYER_ID", "TEAM_ID", gp_col, "MIN"] + list(HUSTLE_COLS.values())
    idx = {name: headers.index(name) for name in required_cols if name in headers}

    pool = []
    for row in rows:
        gp = row[idx[gp_col]] or 0
        mpg = row[idx["MIN"]] or 0
        if gp * mpg < HISTORICAL_MIN_TOTAL:
            continue

        entry = {
            "player_id": row[idx["PLAYER_ID"]],
            "team_id":   row[idx["TEAM_ID"]],
        }
        for our_key, nba_col in HUSTLE_COLS.items():
            if nba_col in idx:
                entry[our_key] = row[idx[nba_col]]
            else:
                entry[our_key] = None
        pool.append(entry)
    return pool


def _attach_hustle_percentiles_for_player(seasons, player_id, pools, current_season):
    """Attach hustle percentiles + raw values to each past season entry.

    For a season >= 2015-16 where the pool exists and the player qualified:
      - Copy the 11 hustle stat values onto the entry
      - Compute pctile for each against the pool

    For a season < 2015-16 (no hustle data possible): mark with
    hustle_available=False so the frontend renders "n/a" rather than "—".

    For the current season: handled separately by
    _attach_current_season_hustle (reads from player.hustle.*).
    """
    for entry in seasons:
        sid = entry["season"]
        if sid == current_season:
            continue  # handled by _attach_current_season_hustle

        # Mark pre-2015-16 seasons explicitly so the UI knows to show n/a
        if sid < HUSTLE_START_SEASON:
            entry["hustle_available"] = False
            continue

        pool = pools.get(sid)
        if pool is None:
            # 2015-16+ season but pool fetch not done — leave fields absent,
            # frontend treats as "didn't qualify" ("—")
            continue

        player_row = next((p for p in pool if p["player_id"] == player_id), None)
        if player_row is None:
            # In the pool-eligible era but didn't qualify this season
            for key in HUSTLE_COLS:
                entry[f"{key}_pctile"] = None
            continue

        # Copy raw values + compute pctiles
        for key in HUSTLE_COLS:
            entry[key] = player_row.get(key)
        for key, invert in HUSTLE_PCTILE_SPEC.items():
            pool_values = [p[key] for p in pool if p.get(key) is not None]
            entry[f"{key}_pctile"] = _percentile(player_row.get(key), pool_values, invert=invert)


def _attach_current_season_hustle(seasons, player, current_season):
    """Current-season bridge for hustle — same Decision 2a pattern as
    _attach_current_season_pctiles, but hustle data lives nested on the
    player object as `player.hustle.<key>.value` / `.pctile`. We flatten
    onto the current-season entry so the frontend reads it identically to
    historical seasons."""
    hustle = player.get("hustle")
    if not hustle:
        return  # player has no current-season hustle data (shouldn't happen for Hawks)

    for entry in seasons:
        if entry["season"] != current_season:
            continue
        for key in HUSTLE_COLS:
            stat = hustle.get(key)
            if isinstance(stat, dict):
                entry[key] = stat.get("value")
                entry[f"{key}_pctile"] = stat.get("pctile")
            else:
                # defensive — if the hustle block uses a flat shape instead
                entry[key] = stat
        break


def _attach_advanced_percentiles_for_player(seasons, player_id, adv_pools, current_season):
    """Attach advanced percentiles to each past season entry. For each
    season, find the player's row in that season's advanced career pool
    (by player_id) and compute pctile for each of the 8 stats against
    the pool. If the player wasn't in the pool (didn't qualify), the
    season's own stat values stay but no pctiles are attached."""
    for entry in seasons:
        sid = entry["season"]
        if sid == current_season:
            continue  # frontend reads pctiles from the live player object

        pool = adv_pools.get(sid)
        if pool is None:
            continue  # historical fetch not done for this season

        # Find this player's row in the pool
        player_row = next((p for p in pool if p["player_id"] == player_id), None)
        if player_row is None:
            # Player didn't qualify in that season's pool (<500 MIN).
            for key in ADV_PCTILE_SPEC:
                entry[f"{key}_pctile"] = None
            continue

        # Also copy the player's own Advanced stat values onto the season
        # entry so the frontend can display them (e.g. entry["reb_pct"] = 0.08).
        for key in ADV_PCTILE_SPEC:
            entry[key] = player_row.get(key)

        # Compute pctile for each stat against the full pool.
        for key, invert in ADV_PCTILE_SPEC.items():
            pool_values = [p[key] for p in pool if p.get(key) is not None]
            entry[f"{key}_pctile"] = _percentile(player_row.get(key), pool_values, invert=invert)


def _attach_percentiles(seasons, pools, current_season):
    """Mutate each entry in `seasons` to add `<stat>_pctile` fields computed
    against the historical pool for its season. The current season is left
    without pctile fields on this path — the frontend reuses the player's
    existing current-season percentiles that live elsewhere on the player
    record (Decision 2a).

    Dec 9: for below-qualifier seasons (gp×mpg < HISTORICAL_MIN_TOTAL), we
    still compute pctiles against the season's qualified pool and tag the
    entry with `pctile_below_qualifier: true`. The frontend uses that flag
    to render the cell colored-but-faded (same visual treatment as the
    `.player-stats td.pctile-cell.faded` rows). Previously we set pctiles
    to None, which made these cells render completely colorless and read
    as a visual bug. Pctiles against the qualifier pool are directionally
    meaningful for small-sample seasons even though they're not strictly
    apples-to-apples."""
    for entry in seasons:
        sid = entry["season"]
        if sid == current_season:
            continue  # frontend reads pctiles from the live player object

        pool = pools.get(sid)
        if pool is None:
            # Historical fetch not done for this season yet. Leave pctiles
            # absent — the frontend treats absence as "no color".
            continue

        # Did this player qualify in that season's pool? Same threshold as
        # the pool filter itself. Below-qualifier seasons still get pctiles
        # computed, just flagged so the frontend can fade them.
        gp = entry.get("gp") or 0
        mpg = entry.get("min") or 0
        below_qualifier = (gp * mpg) < HISTORICAL_MIN_TOTAL

        for key, invert in PCTILE_SPEC.items():
            pool_values = [p[key] for p in pool if p.get(key) is not None]
            entry[f"{key}_pctile"] = _percentile(entry.get(key), pool_values, invert=invert)

        if below_qualifier:
            entry["pctile_below_qualifier"] = True


def _latest_career_file(raw_dir, player_id):
    """Return the newest career_<pid>_<date>.json path for a player, or None."""
    candidates = sorted(raw_dir.glob(f"career_{player_id}_*.json"))
    return candidates[-1] if candidates else None


def _parse_result_set(data, name):
    """Find a named resultSet and return (headers, rows) or (None, [])."""
    for rs in data.get("resultSets", []):
        if rs.get("name") == name:
            return rs.get("headers", []), rs.get("rowSet", [])
    return None, []


def _aggregate(rows, headers, row_filter=None):
    """Sum each stat column across rows. row_filter(row) must return True to
    include the row. Returns a dict shaped like STAT_COLS keys → number.
    None values in a row are treated as 0."""
    out = {}
    for key, col in STAT_COLS.items():
        if col not in headers:
            continue
        idx = headers.index(col)
        total = 0
        for row in rows:
            if row_filter is not None and not row_filter(row):
                continue
            v = row[idx]
            if v is not None:
                total += v
        out[key] = total
    return out


def _season_breakdowns(data):
    """Build a list of per-season rows for the Career Comparison view.

    Each element carries per-game Traditional stats plus derived shooting
    splits (TS%, eFG%). Mid-season trades: NBA.com's rowSet includes BOTH
    per-team rows AND a 'TOT' aggregate row for the same SEASON_ID. We use
    the TOT row for stats (it already has the season totals pre-summed)
    and construct a team display string from the per-team rows, e.g.
    "NOP/ATL". Single-team seasons have just one row and no TOT.
    """
    headers, rows = _parse_result_set(data, "SeasonTotalsRegularSeason")
    if not headers or not rows:
        return []

    # Resolve column indices once. Guard against any column not being
    # present in the response (NBA.com has changed schemas before).
    need = [
        "SEASON_ID", "TEAM_ABBREVIATION", "PLAYER_AGE",
        "GP", "MIN", "PTS", "REB", "OREB", "DREB",
        "AST", "STL", "BLK", "TOV",
        "FGM", "FGA", "FG_PCT",
        "FG3M", "FG3A", "FG3_PCT",
        "FTM", "FTA", "FT_PCT",
    ]
    idx = {name: headers.index(name) for name in need if name in headers}

    # Group rows by SEASON_ID so we can detect mid-season trades.
    by_season = {}
    for row in rows:
        sid = row[idx["SEASON_ID"]]
        if sid:
            by_season.setdefault(sid, []).append(row)

    def _get(row, name, default=0):
        if name not in idx:
            return default
        v = row[idx[name]]
        return v if v is not None else default

    out = []
    for sid in sorted(by_season.keys()):  # chronological (oldest → newest)
        season_rows = by_season[sid]

        # Mid-season trade: prefer TOT row for stats; construct team display
        # from the per-team rows in the order they appear.
        tot_row = next(
            (r for r in season_rows if r[idx["TEAM_ABBREVIATION"]] == "TOT"),
            None,
        )
        if tot_row is not None:
            stat_row = tot_row
            team_display = "/".join(
                r[idx["TEAM_ABBREVIATION"]]
                for r in season_rows
                if r[idx["TEAM_ABBREVIATION"]] != "TOT"
            )
        else:
            stat_row = season_rows[0]
            team_display = stat_row[idx["TEAM_ABBREVIATION"]]

        gp = _get(stat_row, "GP")
        if not gp:
            continue  # no games played; skip

        # Counting stats are season totals; divide by GP for per-game.
        pts  = _get(stat_row, "PTS")
        reb  = _get(stat_row, "REB")
        oreb = _get(stat_row, "OREB")
        dreb = _get(stat_row, "DREB")
        ast  = _get(stat_row, "AST")
        stl  = _get(stat_row, "STL")
        blk  = _get(stat_row, "BLK")
        tov  = _get(stat_row, "TOV")
        fgm  = _get(stat_row, "FGM")
        fga  = _get(stat_row, "FGA")
        fg3m = _get(stat_row, "FG3M")
        fta  = _get(stat_row, "FTA")
        minutes = _get(stat_row, "MIN")

        # Derived shooting splits — standard formulas.
        # TS% = PTS / (2 * (FGA + 0.44 * FTA))
        # eFG% = (FGM + 0.5 * FG3M) / FGA
        ts_denom = 2 * (fga + 0.44 * fta)
        ts_pct = (pts / ts_denom) if ts_denom > 0 else None
        efg_pct = ((fgm + 0.5 * fg3m) / fga) if fga > 0 else None

        age = _get(stat_row, "PLAYER_AGE", default=None)
        age_display = int(age) if age is not None else None

        out.append({
            "season":   sid,
            "team":     team_display,
            "age":      age_display,
            "gp":       gp,
            "min":      round(minutes / gp, 1) if gp else None,
            "pts":      round(pts / gp, 1),
            "reb":      round(reb / gp, 1),
            "oreb":     round(oreb / gp, 1),
            "dreb":     round(dreb / gp, 1),
            "ast":      round(ast / gp, 1),
            "stl":      round(stl / gp, 1),
            "blk":      round(blk / gp, 1),
            "tov":      round(tov / gp, 1),
            "fg_pct":   _get(stat_row, "FG_PCT", default=None),
            "fg3_pct":  _get(stat_row, "FG3_PCT", default=None),
            "ft_pct":   _get(stat_row, "FT_PCT",  default=None),
            "ts_pct":   round(ts_pct, 3) if ts_pct is not None else None,
            "efg_pct":  round(efg_pct, 3) if efg_pct is not None else None,
        })

    return out


# Maps career.seasons[].<key> → the corresponding top-level player-object
# pctile key used by the main dashboard. Most keys are named the same; a
# handful of per-game counting stats differ (pts vs ppg, etc.) because the
# main dashboard uses per-game-abbreviated names while career.seasons uses
# the standard STL/PTS/REB vocabulary.
CURRENT_PCTILE_SRC = {
    # Traditional tab stats (#28) — most keys differ from source because
    # the main dashboard uses per-game-abbreviated names (ppg vs pts).
    "pts":     "ppg_pctile",
    "reb":     "rpg_pctile",
    "ast":     "apg_pctile",
    "stl":     "spg_pctile",
    "blk":     "bpg_pctile",
    "tov":     "tov_pctile",      # already inverted upstream (low TOV = high pctile)
    "fg_pct":  "fg_pct_pctile",
    "fg3_pct": "fg3_pct_pctile",
    "ft_pct":  "ft_pct_pctile",
    "ts_pct":  "ts_pct_pctile",
    "efg_pct": "efg_pct_pctile",
    # Advanced tab stats (#29) — all identity-mapped (same name on both
    # the player object and the career.seasons entry).
    "reb_pct":  "reb_pct_pctile",
    "ast_pct":  "ast_pct_pctile",
    "stl_pct":  "stl_pct_pctile",
    "blk_pct":  "blk_pct_pctile",
    "tov_pct":  "tov_pct_pctile",  # already inverted upstream
    "fta_rate": "fta_rate_pctile",
}

# Map of (career.seasons field) -> (player object source field) for the raw
# Advanced stat VALUES themselves (not the pctiles). Used for the current-
# season entry so the frontend reads e.g. entry["reb_pct"] the same way it
# reads it from historical-season entries. Traditional values (pts/reb/ast)
# are already there from _season_breakdowns; Advanced values aren't, because
# PlayerCareerStats doesn't carry them.
CURRENT_ADV_VALUE_SRC = {
    "reb_pct":  "reb_pct",
    "ast_pct":  "ast_pct",
    "stl_pct":  "stl_pct",
    "blk_pct":  "blk_pct",
    "tov_pct":  "tov_pct",
    "efg_pct":  "efg_pct",
    "ts_pct":   "ts_pct",
    "fta_rate": "fta_rate",
}


def _attach_current_season_pctiles(seasons, player, current_season):
    """Copy the player's existing current-season percentiles onto the career
    season entry for the current season (Decision 2a — keeps current-season
    numbers in lockstep with the Player Stats table and every other surface).
    Also copies the raw Advanced stat values (reb_pct, ast_pct, etc.) so the
    frontend can render them identically to historical-season entries.
    Values are already 0-1 decimals on the player object, so no conversion."""
    for entry in seasons:
        if entry["season"] != current_season:
            continue
        for key, src_field in CURRENT_PCTILE_SRC.items():
            entry[f"{key}_pctile"] = player.get(src_field)
        for key, src_field in CURRENT_ADV_VALUE_SRC.items():
            entry[key] = player.get(src_field)
        break


def _career_block(data):
    """Build the career{} block for one player from its raw file."""
    season_headers, season_rows = _parse_result_set(data, "SeasonTotalsRegularSeason")
    career_headers, career_rows = _parse_result_set(data, "CareerTotalsRegularSeason")

    if season_headers is None or career_headers is None:
        return None

    # --- totals (lifetime) ---
    # Prefer NBA.com's own career-totals row rather than summing ourselves —
    # it handles traded-mid-season rows correctly (the per-season rowSet
    # includes BOTH a per-team row AND a "TOT" row for the same season).
    totals = {}
    if career_rows:
        row = career_rows[0]
        for key, col in STAT_COLS.items():
            if col in career_headers:
                totals[key] = row[career_headers.index(col)]

    # --- hawks_totals (franchise-only) ---
    # Aggregate SeasonTotalsRegularSeason rows where TEAM_ABBREVIATION == 'ATL'.
    # Important: NBA.com's SeasonTotals rows for a traded season include
    # per-team rows AND a "TOT" row with TEAM_ABBREVIATION='TOT'. We want the
    # ATL per-team row only — filtering by 'ATL' naturally excludes 'TOT'.
    hawks_totals = {}
    if season_rows and "TEAM_ABBREVIATION" in season_headers:
        team_idx = season_headers.index("TEAM_ABBREVIATION")
        hawks_totals = _aggregate(
            season_rows,
            season_headers,
            row_filter=lambda r: r[team_idx] == "ATL",
        )

    # --- best single-season for each stat (lifetime, any team) ---
    best = {}
    if season_rows:
        season_idx = season_headers.index("SEASON_ID") if "SEASON_ID" in season_headers else None
        team_idx = season_headers.index("TEAM_ABBREVIATION") if "TEAM_ABBREVIATION" in season_headers else None
        for key in BEST_SEASON_STATS:
            col = STAT_COLS[key]
            if col not in season_headers:
                continue
            col_idx = season_headers.index(col)
            best_value = None
            best_season = None
            for row in season_rows:
                # Skip the per-team rows of a traded season — the 'TOT' row
                # holds the season total and is what best_season should use.
                # A season where the player stayed on one team only has that
                # one row (no 'TOT' row), so this still catches it.
                if team_idx is not None and row[team_idx] != "TOT":
                    # Check if the player was traded this season by looking for
                    # another row with the same SEASON_ID. If so, skip this
                    # non-TOT row.
                    sid = row[season_idx] if season_idx is not None else None
                    if sid is not None:
                        multi = sum(
                            1 for r in season_rows
                            if r[season_idx] == sid and r[team_idx] != "TOT"
                        )
                        if multi > 1:
                            continue  # this is a per-team split row; prefer TOT
                v = row[col_idx]
                if v is None:
                    continue
                if best_value is None or v > best_value:
                    best_value = v
                    best_season = row[season_idx] if season_idx is not None else None
            best[key] = {"value": best_value, "season": best_season}

    # --- distinct regular-season seasons played ---
    # Count distinct SEASON_ID, ignoring per-team split rows so a traded
    # season still counts once.
    seasons = set()
    if season_rows and "SEASON_ID" in season_headers:
        idx = season_headers.index("SEASON_ID")
        for row in season_rows:
            if row[idx]:
                seasons.add(row[idx])

    return {
        "totals": totals,
        "hawks_totals": hawks_totals,
        "best_season": best,
        "seasons_played": len(seasons),
        "seasons": _season_breakdowns(data),
    }


def _load_league_roster():
    """Return [(player_id, player_name)] from the latest league_base file.

    Phase 1 helper: we need every league player's ID to produce per-player
    career files, not just the Hawks roster.
    """
    raw_dir = Path(RAW_DATA_DIR) / SEASON
    files = sorted(raw_dir.glob("league_base_*.json"))
    if not files:
        return []
    with open(files[-1]) as f:
        data = json.load(f)
    rs = next(r for r in data["resultSets"] if r["name"] == "LeagueDashPlayerStats")
    h = rs["headers"]
    pid_i = h.index("PLAYER_ID")
    name_i = h.index("PLAYER_NAME")
    return [(row[pid_i], row[name_i]) for row in rs["rowSet"]]


def _load_current_season_lookups():
    """Walk the 30 per-team current-season files once and build two
    {player_id -> data} dicts so write_per_player_files can enrich each
    player's current-season career entry without re-reading those files.

    Returns:
      (current_pctile_lookup, current_hustle_lookup)

    current_pctile_lookup[pid] is a dict shaped like one row from
    team_player_stats (ppg_pctile, rpg_pctile, ..., reb_pct, usg_pct, etc.)
    — the same shape _attach_current_season_pctiles reads from the live
    hawks.players[*] object.

    current_hustle_lookup[pid] is the player's `hustle` sub-dict
    (contested_shots: {value, pctile}, deflections: {value, pctile}, ...)
    — the same shape _attach_current_season_hustle reads from
    hawks.players[*]['hustle'].

    Either dict may miss a player (traded between the file build and the
    career-file fetch, or didn't qualify for one but not the other). The
    attach_* helpers handle missing data gracefully — they just leave the
    relevant pctiles None for that player's current-season entry.
    """
    public = Path("app/public")

    current_pctile_lookup = {}
    tps_files = list(public.glob(f"team_player_stats-*-{SEASON}.json"))
    for fp in tps_files:
        try:
            with open(fp) as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError):
            continue
        for player in data.get("players", []):
            pid = player.get("id")
            if pid is not None:
                current_pctile_lookup[pid] = player

    current_hustle_lookup = {}
    hustle_dir = public / "hustle"
    if hustle_dir.exists():
        for fp in hustle_dir.glob(f"*-{SEASON}.json"):
            try:
                with open(fp) as f:
                    data = json.load(f)
            except (json.JSONDecodeError, OSError):
                continue
            for player in data.get("players", []):
                pid = player.get("id")
                if pid is not None and isinstance(player.get("hustle"), dict):
                    current_hustle_lookup[pid] = player["hustle"]

    print(f"[transform-player-career] loaded current-season lookups: "
          f"{len(current_pctile_lookup)} players (traditional+advanced), "
          f"{len(current_hustle_lookup)} players (hustle), "
          f"from {len(tps_files)} team_player_stats files")
    return current_pctile_lookup, current_hustle_lookup


def write_per_player_files(raw_dir: Path, pools=None, adv_pools=None,
                           hustle_pools=None, current_pctile_lookup=None,
                           current_hustle_lookup=None) -> None:
    """Write app/public/careers/<pid>-<SEASON>.json for every league player
    who has a career raw file on disk.

    Dec 9: now runs the full enrichment pipeline (historical Traditional /
    Advanced / Hustle pctiles + current-season Traditional / Advanced / Hustle
    from per-team files) on each player before writing, so non-Hawks per-
    player files get the same career-enriched shape Hawks do in hawksData.
    This unblocks CareerPage working for any player, not just Hawks.

    Pools and current-season lookups are passed in (built once in run()
    and reused) — not loaded per-player, since 485 × 13 seasons × several
    file reads would be slow and redundant.

    File shape (with Dec 9 enrichment):
      {
        "player_id": 1630700,
        "player_name": "Dyson Daniels",
        "season": "2026-27",
        "generated_at": "2026-12-09T...",
        "career": {
          totals, hawks_totals, best_season, seasons_played,
          seasons: [
            { season, team, age, gp, min, pts, reb, ...,
              <stat>_pctile fields,
              pctile_below_qualifier?: true,
              hustle_available?: false,
              Advanced values (reb_pct, ast_pct, usg_pct, ...) and pctiles,
              Hustle values (contested_shots, deflections, ...) and pctiles,
            },
            ...
          ]
        }
      }
    """
    PER_PLAYER_DIR.mkdir(parents=True, exist_ok=True)
    roster = _load_league_roster()
    if not roster:
        print("[transform-player-career] WARNING: no league_base file; skipping per-player writes")
        return

    # Defaults so the function still works if called without pools (keeps
    # backwards compat for any caller that doesn't need enrichment).
    pools = pools or {}
    adv_pools = adv_pools or {}
    hustle_pools = hustle_pools or {}
    current_pctile_lookup = current_pctile_lookup or {}
    current_hustle_lookup = current_hustle_lookup or {}

    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    written = 0
    missing = 0
    for pid, name in roster:
        src = _latest_career_file(raw_dir, pid)
        if src is None:
            missing += 1
            continue
        with open(src) as f:
            raw = json.load(f)
        block = _career_block(raw)
        if block is None:
            missing += 1
            continue

        # Dec 9: enrich seasons with the same calls the Hawks loop uses in
        # run(). _attach_current_season_pctiles / _attach_current_season_hustle
        # take a player-shaped object — for Hawks that's the live
        # hawks.players[*] record; for non-Hawks we synthesize an equivalent
        # dict from the per-team files loaded into current_*_lookup.
        seasons = block.get("seasons", [])
        if seasons:
            _attach_percentiles(seasons, pools, SEASON)
            _attach_advanced_percentiles_for_player(seasons, pid, adv_pools, SEASON)
            _attach_hustle_percentiles_for_player(seasons, pid, hustle_pools, SEASON)

            # Build a pseudo-player object for the current-season attach
            # helpers. They only read the keys listed in CURRENT_PCTILE_SRC /
            # CURRENT_ADV_VALUE_SRC / the hustle sub-dict — all of which
            # live on team_player_stats rows and hustle file entries.
            tps_row = current_pctile_lookup.get(pid, {})
            hustle_row = current_hustle_lookup.get(pid)
            pseudo_player = dict(tps_row)  # shallow copy so we don't mutate the shared lookup
            if hustle_row:
                pseudo_player["hustle"] = hustle_row
            _attach_current_season_pctiles(seasons, pseudo_player, SEASON)
            _attach_current_season_hustle(seasons, pseudo_player, SEASON)

        out_path = PER_PLAYER_DIR / f"{pid}-{SEASON}.json"
        out_path.write_text(json.dumps({
            "player_id": pid,
            "player_name": name,
            "season": SEASON,
            "generated_at": generated_at,
            "career": block,
        }, indent=2))
        written += 1

    print(f"[transform-player-career] wrote {written} per-player files to {PER_PLAYER_DIR} ({missing} missing raw files)")


def run():
    # NOTE: no season-match check — PlayerCareerStats spans all seasons.
    raw_dir = Path(RAW_DATA_DIR) / SEASON
    data_path = Path("app/public") / HAWKS_DATA_FILENAME

    with open(data_path) as f:
        hawks = json.load(f)

    # ─── Pass 1: build each player's career block (incl. the seasons array) ───
    enriched = 0
    missing = 0
    all_past_seasons = set()
    for player in hawks.get("players", []):
        pid = player["id"]
        src = _latest_career_file(raw_dir, pid)
        if src is None:
            missing += 1
            continue

        with open(src) as f:
            raw = json.load(f)

        block = _career_block(raw)
        if block is None:
            missing += 1
            continue

        player["career"] = block
        enriched += 1

        # Collect past seasons across all players so we can preload each pool
        # exactly once below rather than per-player.
        for s in block.get("seasons", []):
            sid = s.get("season")
            if sid and sid != SEASON:
                all_past_seasons.add(sid)

    # ─── Pass 2: preload every needed historical pool once, then attach pctiles ───
    # Preloading avoids reading the same files once per player (14 Hawks ×
    # 13 past seasons × 2 pool types = 364 reads vs 26 with preloading).
    # A missing pool file (fetch not run yet for that season) just means we
    # skip pctiles for that season — the frontend treats absence as "no color".
    #
    # Dec 15 PM: broaden the preload set to include EVERY historical season
    # available on disk, not just seasons current Hawks have played.
    # Reason: non-Hawks players (LeBron since 2003-04, Chris Paul since
    # 2005-06, etc.) have career entries stretching back further than any
    # Hawks player. Without this broadening, their pre-Hawks-minimum
    # seasons rendered as uncolored rows even though the historical pool
    # existed on disk. Union in every `data/raw/historical/<season>/`
    # directory so the per-player write pass can attach pctiles for the
    # full span.
    for hist_season_dir in HISTORICAL_POOL_DIR.iterdir() if HISTORICAL_POOL_DIR.exists() else []:
        if hist_season_dir.is_dir() and (hist_season_dir / "league_base.json").exists():
            all_past_seasons.add(hist_season_dir.name)

    pools = {}
    pools_missing = []
    for sid in sorted(all_past_seasons):
        pool = _load_historical_pool(sid)
        if pool is None:
            pools_missing.append(sid)
        else:
            pools[sid] = pool

    # #29 Nov 26: Advanced pool — joins league_base + league_advanced + team
    # pools to produce per-season pools of qualified players with their 8
    # Overall Efficiency stats already computed.
    adv_pools = {}
    adv_pools_missing = []
    for sid in sorted(all_past_seasons):
        pool = _load_advanced_career_pool(sid)
        if pool is None:
            adv_pools_missing.append(sid)
        else:
            adv_pools[sid] = pool

    # #29 part 2 Nov 26: Hustle pool. Pre-2015-16 seasons are explicitly
    # skipped (no hustle data exists). Any missing 2015-16+ pool means the
    # fetch didn't happen and that season's hustle pctiles will be absent
    # (frontend shows "—" for that case, distinct from "n/a" for pre-2015-16).
    hustle_pools = {}
    hustle_pools_missing = []
    for sid in sorted(all_past_seasons):
        if sid < HUSTLE_START_SEASON:
            continue  # no file expected; the per-player attach handles the n/a flag
        pool = _load_historical_hustle_pool(sid)
        if pool is None:
            hustle_pools_missing.append(sid)
        else:
            hustle_pools[sid] = pool

    for player in hawks.get("players", []):
        seasons = player.get("career", {}).get("seasons", [])
        if seasons:
            _attach_percentiles(seasons, pools, SEASON)
            _attach_advanced_percentiles_for_player(seasons, player["id"], adv_pools, SEASON)
            _attach_hustle_percentiles_for_player(seasons, player["id"], hustle_pools, SEASON)
            _attach_current_season_pctiles(seasons, player, SEASON)
            _attach_current_season_hustle(seasons, player, SEASON)

    with open(data_path, "w") as f:
        json.dump(hawks, f, indent=2)

    # Phase 1 (Dec 2 2026): write per-player files for all league players.
    # This runs AFTER the Hawks merge so Hawks players' per-player files
    # get the raw career block.
    #
    # Dec 9: per-player files now receive the SAME full enrichment Hawks get
    # in hawksData — historical pctiles (Traditional / Advanced / Hustle) via
    # the pools already loaded above, plus current-season Traditional /
    # Advanced / Hustle pulled from the per-team files via per-player lookups.
    # This unblocks CareerPage working for every league player, not just the
    # 14 Hawks. File size grows ~3-4× per player but still well under Vercel
    # limits.
    current_pctile_lookup, current_hustle_lookup = _load_current_season_lookups()
    write_per_player_files(
        raw_dir,
        pools=pools,
        adv_pools=adv_pools,
        hustle_pools=hustle_pools,
        current_pctile_lookup=current_pctile_lookup,
        current_hustle_lookup=current_hustle_lookup,
    )

    # Report what landed and (importantly) what didn't, so a missing historical
    # fetch doesn't fail silently.
    print(f"[transform-player-career] enriched {enriched} players, missing {missing}")
    if pools:
        print(f"[transform-player-career] loaded {len(pools)} historical pools: "
              f"{', '.join(sorted(pools.keys()))}")
    if pools_missing:
        print(f"[transform-player-career] WARNING: no Base pool for seasons "
              f"{', '.join(pools_missing)} — career-view Traditional pctiles skipped. "
              f"Run: python3 -m pipeline.fetch_league_historical "
              f"{' '.join(pools_missing)}")
    if adv_pools:
        print(f"[transform-player-career] loaded {len(adv_pools)} Advanced pools")
    if adv_pools_missing:
        print(f"[transform-player-career] WARNING: no Advanced pool for seasons "
              f"{', '.join(adv_pools_missing)} — career-view Advanced pctiles skipped. "
              f"Run: python3 -m pipeline.fetch_league_historical --measure advanced "
              f"{' '.join(adv_pools_missing)} && "
              f"python3 -m pipeline.fetch_team_historical "
              f"{' '.join(adv_pools_missing)}")
    if hustle_pools:
        print(f"[transform-player-career] loaded {len(hustle_pools)} Hustle pools")
    if hustle_pools_missing:
        print(f"[transform-player-career] WARNING: no Hustle pool for seasons "
              f"{', '.join(hustle_pools_missing)} — career-view Hustle pctiles skipped. "
              f"Run: python3 -m pipeline.fetch_hustle_historical "
              f"{' '.join(hustle_pools_missing)}")


if __name__ == "__main__":
    run()
