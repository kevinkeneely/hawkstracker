"""
Build one row per (player, game) for the HIM SPM/RAPM model.

Joins:
  - app/public/team_game_logs/<tid>-<season>.json      player & game totals
  - data/raw/league_boxscores/<gid>.json               PlayerStats (oreb/dreb/pf),
                                                       TeamStats (team/opp totals)
  - app/public/boxscores/<gid>-hustle.json             deflections
  - app/public/boxscores/<gid>-scoring.json            percentageAssistedFGM → astd_fgm
  - app/public/team_rosters-<season>.json              birthdate → age, age_days

Output: app/public/player_games-<season>.json

Columns are exactly what pipeline/nba_split_prior_rapm.FEATURE_COLS consumes,
plus join keys (player_id, game_id, game_date, team_id, opp_team_id, player_name).

Imputation (Decision 2 Option B, Dec 28 2026): missing `deflections` or
`astd_fgm` are replaced with the season-level league average over all
player-games that DO have the value. Flagged in /projects/.../topics/
metrics-research.md as a thing to revisit once HIM v1 is live.

Only rows where MIN > 0 are emitted (no DNPs).

Usage:
    python3 -m pipeline.build_player_games                       # current season
    python3 -m pipeline.build_player_games --season 2025-26      # one historical
    python3 -m pipeline.build_player_games --seasons 2026-27 2025-26  # batch
"""
import argparse
import json
from datetime import datetime, date
from pathlib import Path

from pipeline.league_box_cache import ensure_local as _ensure_local_box

from pipeline.config import SEASON as DEFAULT_SEASON

APP_PUBLIC = Path("app/public")
RAW_BOXES  = Path("data/raw/league_boxscores")
LOCAL_BOX  = APP_PUBLIC / "boxscores"

NBA_TEAM_IDS = frozenset(range(1610612737, 1610612767))


# ──────────────── helpers ────────────────

def _parse_minutes(min_str) -> float:
    """PlayerStats MIN is 'MM:SS' as string, or 'MM.FF' decimal, or numeric."""
    if min_str is None or min_str == "":
        return 0.0
    if isinstance(min_str, (int, float)):
        return float(min_str)
    s = str(min_str).strip()
    if ":" in s:
        try:
            m, sec = s.split(":")
            return float(m) + float(sec) / 60.0
        except ValueError:
            return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def _load_json(p: Path):
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text())
    except (json.JSONDecodeError, OSError):
        return None


def _season_end_year(season: str) -> int:
    """'2026-27' → 2027"""
    return int(season.split("-")[0]) + 1


# ──────────────── source loaders ────────────────

def load_birthdate_index(season: str) -> dict:
    """player_id → birthdate (ISO 'YYYY-MM-DD') or None if unknown.

    Birthdates don't change across seasons, so we load from EVERY
    team_rosters-*.json on disk and merge — a player found in any year's
    roster covers every other year. The requested season loads first so
    its entries win on ties (shouldn't matter since the dates are stable,
    but keeps precedence deterministic).

    Added Dec 28, 2026 after the first build_player_games run on 2025-26
    came back with 0/26804 birthdates because the historical roster file
    predated the birthdate transform. This makes the join robust to any
    future season gap too.
    """
    out = {}
    # Primary pass: requested season first (wins on conflicts)
    primary = _load_json(APP_PUBLIC / f"team_rosters-{season}.json")
    _merge_birthdates(primary, out)

    # Fallback pass: every OTHER team_rosters-*.json on disk
    for other in sorted(APP_PUBLIC.glob("team_rosters-*.json")):
        if other.name == f"team_rosters-{season}.json":
            continue
        _merge_birthdates(_load_json(other), out)

    if not out:
        print(f"[player-games] WARN: no birthdates found in any team_rosters-*.json — all ages will be None")
    return out


def _merge_birthdates(rosters, out: dict) -> None:
    """Pull player_id → birthdate pairs from one team_rosters file into `out`,
    without overwriting entries already present."""
    if not rosters:
        return
    for team_block in rosters.get("teams", {}).values():
        for p in team_block.get("players", []):
            pid = p.get("player_id")
            bd = p.get("birthdate")
            if pid and bd and pid not in out:
                out[pid] = bd


def load_player_game_logs(season: str) -> dict:
    """{(player_id, game_id): row} drawn from team_game_logs/<tid>-<season>.json."""
    out = {}
    for tid in NBA_TEAM_IDS:
        tgl = _load_json(APP_PUBLIC / "team_game_logs" / f"{tid}-{season}.json")
        if not tgl:
            continue
        for p in tgl.get("players", []):
            pid = p.get("id")
            for g in p.get("games", []):
                gid = g.get("game_id")
                if pid and gid:
                    out[(pid, gid)] = {
                        **g,
                        "player_id": pid,
                        "player_name": p.get("name"),
                        "team_id": tid,
                    }
    return out


def load_played_game_ids(season: str) -> list:
    """Final games in regular (002), playoff (004), or play-in (005)."""
    sched = _load_json(APP_PUBLIC / f"league_schedule-{season}.json")
    if not sched:
        return []
    seen = set()
    out = []
    for tid_s, tinfo in sched.get("schedules_by_team", {}).items():
        try:
            tid = int(tid_s)
        except ValueError:
            continue
        if tid not in NBA_TEAM_IDS:
            continue
        for g in tinfo.get("games", []):
            gid = g.get("game_id")
            if gid and g.get("status_code") == 3 and gid not in seen:
                if gid[:3] in ("002", "004", "005"):
                    seen.add(gid)
                    out.append((gid, g.get("date")))
    return sorted(out)


# ──────────────── per-game extractors ────────────────

def extract_playerstats_per_game(gid: str) -> dict:
    """{player_id: {oreb, dreb, pf, mp_parsed}} from the raw NBA PlayerStats row.

    Routes through league_box_cache.ensure_local so Hawks games (whose
    traditional boxes live in the legacy app/public/boxscores/ dir) are
    found via the fallback and don't silently drop out of the output.
    Session 5 fix (#8)."""
    try:
        box_path = _ensure_local_box(gid)
    except Exception:
        return {}
    d = _load_json(box_path)
    if not d:
        return {}
    for rs in d.get("resultSets", []):
        if rs.get("name") == "PlayerStats":
            headers = rs.get("headers", [])
            try:
                pid_i  = headers.index("PLAYER_ID")
                oreb_i = headers.index("OREB")
                dreb_i = headers.index("DREB")
                pf_i   = headers.index("PF")
                min_i  = headers.index("MIN")
            except ValueError:
                return {}
            out = {}
            for row in rs.get("rowSet", []):
                pid = row[pid_i]
                out[pid] = {
                    "oreb": row[oreb_i] or 0,
                    "dreb": row[dreb_i] or 0,
                    "pf":   row[pf_i] or 0,
                    "mp_parsed": _parse_minutes(row[min_i]),
                }
            return out
    return {}


def extract_teamstats_per_game(gid: str) -> dict:
    """{team_id: {mp, fgm, oreb, dreb, fga, fg3a}} for both teams in this game.

    Same cache/legacy routing as extract_playerstats_per_game — see that
    function's docstring. Session 5 fix (#8)."""
    try:
        box_path = _ensure_local_box(gid)
    except Exception:
        return {}
    d = _load_json(box_path)
    if not d:
        return {}
    for rs in d.get("resultSets", []):
        if rs.get("name") == "TeamStats":
            headers = rs.get("headers", [])
            try:
                tid_i   = headers.index("TEAM_ID")
                min_i   = headers.index("MIN")
                fgm_i   = headers.index("FGM")
                oreb_i  = headers.index("OREB")
                dreb_i  = headers.index("DREB")
                fga_i   = headers.index("FGA")
                fg3a_i  = headers.index("FG3A")
            except ValueError:
                return {}
            out = {}
            for row in rs.get("rowSet", []):
                tid = row[tid_i]
                out[tid] = {
                    "tm_mp":   _parse_minutes(row[min_i]),
                    "tm_fgm":  row[fgm_i] or 0,
                    "tm_oreb": row[oreb_i] or 0,
                    "tm_dreb": row[dreb_i] or 0,
                    "tm_fga":  row[fga_i] or 0,
                    "tm_fg3a": row[fg3a_i] or 0,
                }
            return out
    return {}


def extract_hustle_per_game(gid: str) -> dict:
    """{player_id: {"deflections": N, "charges_drawn": N}} from the hustle box
    score, or {} if missing. Added charges_drawn Dec 31 2026 for the HIM
    disruption_per_100 feature experiment (Session 12). Pulled from the same
    NBA.com Hustle box score at boxScoreHustle.{homeTeam|awayTeam}.players[].
    statistics.chargesDrawn — same source and shape as deflections, so
    availability tracks deflections (both present or both missing per game)."""
    d = _load_json(LOCAL_BOX / f"{gid}-hustle.json")
    if not d:
        return {}
    root = d.get("boxScoreHustle", {})
    out = {}
    for team_key in ("homeTeam", "awayTeam"):
        for p in root.get(team_key, {}).get("players", []):
            pid = p.get("personId")
            stats = p.get("statistics") or {}
            if pid is not None:
                out[pid] = {
                    "deflections":   stats.get("deflections")   or 0,
                    "charges_drawn": stats.get("chargesDrawn")  or 0,
                }
    return out


def extract_scoring_per_game(gid: str) -> dict:
    """{player_id: percentageAssistedFGM float 0-1} from scoring box, or {} if missing."""
    d = _load_json(LOCAL_BOX / f"{gid}-scoring.json")
    if not d:
        return {}
    root = d.get("boxScoreScoring", {})
    out = {}
    for team_key in ("homeTeam", "awayTeam"):
        for p in root.get(team_key, {}).get("players", []):
            pid = p.get("personId")
            stats = p.get("statistics") or {}
            if pid is not None:
                pct = stats.get("percentageAssistedFGM")
                if pct is not None:
                    out[pid] = float(pct)
    return out


# ──────────────── main build ────────────────

def build_for_season(season: str, today: date) -> dict:
    print(f"\n[player-games] building for {season}")

    bdays = load_birthdate_index(season)
    print(f"[player-games]   loaded {len(bdays)} birthdates")

    player_games = load_player_game_logs(season)
    print(f"[player-games]   loaded {len(player_games)} (player, game) base rows")

    played = load_played_game_ids(season)
    print(f"[player-games]   {len(played)} played games in schedule")

    rows = []
    games_with_hustle = games_with_scoring = 0
    rows_missing_deflections = rows_missing_astd = 0
    rows_missing_charges = 0
    rows_missing_birthdate = 0

    for i, (gid, gdate_str) in enumerate(played, 1):
        if i % 200 == 0:
            print(f"[player-games]   {i}/{len(played)} games processed")

        ps  = extract_playerstats_per_game(gid)
        ts  = extract_teamstats_per_game(gid)
        hus = extract_hustle_per_game(gid)
        sc  = extract_scoring_per_game(gid)

        if hus: games_with_hustle += 1
        if sc:  games_with_scoring += 1
        if not ps or not ts:
            continue  # core box missing — can't build any row for this game

        team_ids_in_game = list(ts.keys())
        if len(team_ids_in_game) != 2:
            continue  # malformed

        try:
            gdate = datetime.strptime(gdate_str, "%Y-%m-%d").date() if gdate_str else None
        except ValueError:
            gdate = None

        for team_id in team_ids_in_game:
            opp_team_id = [t for t in team_ids_in_game if t != team_id][0]
            tm_block  = ts[team_id]
            opp_block = ts[opp_team_id]

            for pid, ps_row in ps.items():
                if ps_row["mp_parsed"] <= 0:
                    continue  # DNP
                base = player_games.get((pid, gid))
                if base is None or base.get("team_id") != team_id:
                    continue  # this row is the other team's player

                bd_str = bdays.get(pid)
                age = None
                if bd_str and gdate:
                    try:
                        bd = datetime.strptime(bd_str, "%Y-%m-%d").date()
                        age = (gdate - bd).days / 365.25
                    except ValueError:
                        pass
                if age is None:
                    rows_missing_birthdate += 1

                hus_row = hus.get(pid)
                if hus_row is None:
                    deflections = None
                    charges_drawn = None
                    rows_missing_deflections += 1
                    rows_missing_charges += 1
                else:
                    deflections   = hus_row.get("deflections")
                    charges_drawn = hus_row.get("charges_drawn")

                fgm = base.get("fgm") or 0
                pct_astd = sc.get(pid)
                if pct_astd is None:
                    astd_fgm = None
                    rows_missing_astd += 1
                else:
                    astd_fgm = pct_astd * fgm

                age_days = (today - gdate).days if gdate else None

                rows.append({
                    "player_id": pid,
                    "player_name": base.get("player_name"),
                    "game_id": gid,
                    "game_date": gdate_str,
                    "team_id": team_id,
                    "opp_team_id": opp_team_id,
                    "mp":   ps_row["mp_parsed"],
                    "poss":     base.get("poss"),
                    "opp_poss": base.get("opp_poss"),
                    "pts":  base.get("pts") or 0,
                    "fga":  base.get("fga") or 0,
                    "fgm":  fgm,
                    "fg3a": base.get("fg3a") or 0,
                    "fta":  base.get("fta") or 0,
                    "ast":  base.get("ast") or 0,
                    "tov":  base.get("tov") or 0,
                    "stl":  base.get("stl") or 0,
                    "blk":  base.get("blk") or 0,
                    "oreb": ps_row["oreb"],
                    "dreb": ps_row["dreb"],
                    "pf":   ps_row["pf"],
                    "astd_fgm":    astd_fgm,      # may be None → imputed below
                    "deflections": deflections,   # may be None → imputed below
                    "charges_drawn": charges_drawn,   # may be None → imputed below (Session 12)
                    "tm_mp":   tm_block["tm_mp"],
                    "tm_fgm":  tm_block["tm_fgm"],
                    "tm_oreb": tm_block["tm_oreb"],
                    "tm_dreb": tm_block["tm_dreb"],
                    "opp_fga":  opp_block["tm_fga"],
                    "opp_fg3a": opp_block["tm_fg3a"],
                    "opp_dreb": opp_block["tm_dreb"],
                    "opp_oreb": opp_block["tm_oreb"],
                    "age":      age,
                    "age_days": age_days,
                })

    # Decision 2 Option B: impute missing deflections and astd_fgm with
    # season-level league average over rows that DO have the value.
    # Age imputation (Dec 28, 2026): fill missing `age` with 26.0 so
    # `age - 26` in the SPM centering = 0 (league-average aged). Prevents
    # the SPM Ridge fit from erroring on NaN input for the ~2% of rows
    # where birthdate is unknown. FLAGGED in /projects/.../topics/
    # metrics-research.md to revisit once HIM is live — ideally we'd
    # resolve the remaining birthdates via nba_api.CommonPlayerInfo
    # rather than impute, since league-average age for a 20-year-old
    # G-League callup is a misleading prior.
    if rows:
        defl_vals = [r["deflections"]   for r in rows if r["deflections"]   is not None]
        astd_vals = [r["astd_fgm"]      for r in rows if r["astd_fgm"]      is not None]
        chrg_vals = [r["charges_drawn"] for r in rows if r["charges_drawn"] is not None]
        avg_defl = sum(defl_vals) / len(defl_vals) if defl_vals else 0.0
        avg_astd = sum(astd_vals) / len(astd_vals) if astd_vals else 0.0
        avg_chrg = sum(chrg_vals) / len(chrg_vals) if chrg_vals else 0.0
        for r in rows:
            if r["deflections"]   is None: r["deflections"]   = avg_defl
            if r["astd_fgm"]      is None: r["astd_fgm"]      = avg_astd
            if r["charges_drawn"] is None: r["charges_drawn"] = avg_chrg  # Session 12
            if r["age"]           is None: r["age"]           = 26.0  # SPM-centering midpoint

    print(f"\n[player-games] {season} summary:")
    print(f"   rows emitted:                 {len(rows):,}")
    print(f"   games with hustle file:       {games_with_hustle:,} / {len(played):,}")
    print(f"   games with scoring file:      {games_with_scoring:,} / {len(played):,}")
    print(f"   rows missing deflections:     {rows_missing_deflections:,} (imputed)")
    print(f"   rows missing charges_drawn:   {rows_missing_charges:,} (imputed)")
    print(f"   rows missing astd_fgm:        {rows_missing_astd:,} (imputed)")
    print(f"   rows missing birthdate:       {rows_missing_birthdate:,} (age=null)")

    return {
        "season": season,
        "generated_at": datetime.now().isoformat(),
        "n_rows": len(rows),
        "coverage": {
            "games_with_hustle":  games_with_hustle,
            "games_with_scoring": games_with_scoring,
            "games_total":        len(played),
            "rows_imputed_deflections":   rows_missing_deflections,
            "rows_imputed_charges_drawn": rows_missing_charges,
            "rows_imputed_astd_fgm":      rows_missing_astd,
            "rows_missing_birthdate":   rows_missing_birthdate,
        },
        "rows": rows,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", help="single season like 2026-27")
    ap.add_argument("--seasons", nargs="+", help="multiple seasons to build")
    args = ap.parse_args()

    if args.seasons:
        seasons = args.seasons
    elif args.season:
        seasons = [args.season]
    else:
        seasons = [DEFAULT_SEASON]

    today = date.today()
    for season in seasons:
        out = build_for_season(season, today)

        # Session 15 (Jan 2 2027): sanity gate before writing.
        # build_player_games depends on traditional box scores via
        # league_box_cache.ensure_local, which silently falls back to
        # {} in extract_playerstats_per_game/extract_teamstats_per_game
        # if the R2 download 404s. That failure mode was only discovered
        # by luck during the 2024-25 parity pass, so lock it out here.
        rows = out.get("rows", [])
        games_total = out.get("coverage", {}).get("games_total") or 0
        if games_total > 0:
            rows_per_game = len(rows) / games_total
            mp_vals = [r.get("mp") or 0 for r in rows]
            dreb_vals = [r.get("dreb") or 0 for r in rows]
            mean_mp   = sum(mp_vals)   / len(mp_vals)   if mp_vals   else 0
            mean_dreb = sum(dreb_vals) / len(dreb_vals) if dreb_vals else 0

            # Thresholds: a healthy season averages ~19.5 rows/game, ~23 mp,
            # ~3.5 dreb. Floors picked well below that so only silent-empty
            # fallbacks trip — not normal variance (short-rotation games,
            # mid-season small samples).
            MIN_ROWS_PER_GAME = 15.0
            MIN_MEAN_MP       = 10.0
            MIN_MEAN_DREB     = 1.0
            problems = []
            if rows_per_game < MIN_ROWS_PER_GAME:
                problems.append(
                    f"rows/game = {rows_per_game:.1f} < {MIN_ROWS_PER_GAME} "
                    f"(have {len(rows):,} rows across {games_total:,} games)"
                )
            if mean_mp < MIN_MEAN_MP:
                problems.append(f"mean mp = {mean_mp:.2f} < {MIN_MEAN_MP} "
                                f"(likely missing traditional box scores)")
            if mean_dreb < MIN_MEAN_DREB:
                problems.append(f"mean dreb = {mean_dreb:.2f} < {MIN_MEAN_DREB} "
                                f"(likely missing traditional box scores)")
            if problems:
                raise RuntimeError(
                    f"[player-games] SANITY CHECK FAILED for {season}:\n  - "
                    + "\n  - ".join(problems)
                    + "\nNOT writing output. Likely cause: R2 is missing "
                      f"traditional box scores for {season}. Run "
                      f"`python -m pipeline.fetch_league_boxscores --season {season} "
                      f"--types traditional` before retrying."
                )
            print(f"[player-games] sanity check OK: {len(rows):,} rows "
                  f"({rows_per_game:.1f}/game), mean mp={mean_mp:.1f}, "
                  f"mean dreb={mean_dreb:.2f}")

        path = APP_PUBLIC / f"player_games-{season}.json"
        path.write_text(json.dumps(out))
        kb = path.stat().st_size // 1024
        print(f"[player-games] wrote {path} ({kb:,} KB)")


if __name__ == "__main__":
    main()
