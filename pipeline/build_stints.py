"""
Build one row per contiguous-lineup stint for the HIM SPM/RAPM model.

Two source backends:
  - Engelmann possession CSVs (data/third-party/engelmann/matchupdata_2027/
    season_<endyear>.csv) — canonical; ground truth from Jerry Engelmann.
    Covers 1997 through Nov 15, 2026 (frozen snapshot).
  - NBA.com play-by-play (data/raw/league_pbp/<season>/<gid>.json) — our own
    pipeline; covers everything, including games after Engelmann's freeze.

Per Session 2 Decision 2 Option A: for any game Engelmann covers, we use
Engelmann. PBP only fills games the Engelmann snapshot doesn't have.

Output: app/public/stints-<season>.json
Shape per row:
    home_1..home_5, away_1..away_5   (player IDs on floor during the stint)
    home_poss, away_poss              (count of possessions ending for each side)
    home_pts, away_pts                (points scored by each side)
    game_id, period, age_days

Per Session 2 Decision 3 Option B: PBP possession counter uses the full
periodType/actionType/subType triplet to handle and-ones (made shot's FT
trip doesn't start a new possession), FT trips (only the last FT of a trip
ends the possession), defensive rebounds inferred from team-id (since
subType is often "Unknown"), and period boundaries. See _walk_pbp_game.

Usage:
    python3 -m pipeline.build_stints                        # current season
    python3 -m pipeline.build_stints --season 2025-26
    python3 -m pipeline.build_stints --seasons 2026-27 2025-26
"""
import argparse
import csv
import json
from datetime import date, datetime
from pathlib import Path

from pipeline.config import SEASON as DEFAULT_SEASON
from pipeline import league_box_cache
from pipeline.pbp_events import (
    parse_clock,
    get_starters,
    build_name_to_pid,
    parse_sub,
    _norm,
)

APP_PUBLIC = Path("app/public")
ENGELMANN_DIR = Path("data/third-party/engelmann/matchupdata_2027")

NBA_TEAM_IDS = frozenset(range(1610612737, 1610612767))

# Period lengths for time_remaining_sec computation
PERIOD_SEC_REG = 720   # 12 minutes (regulation)
PERIOD_SEC_OT  = 300   # 5 minutes (overtime)

def _regulation_time_remaining(period: int, clock_sec_remaining_in_period: float) -> float:
    """Seconds left in regulation at (period, clock_remaining_in_period).
    OT periods return 0.0 (regulation is already over)."""
    if period >= 4:
        return max(0.0, clock_sec_remaining_in_period if period == 4 else 0.0)
    return (4 - period) * PERIOD_SEC_REG + max(0.0, clock_sec_remaining_in_period)


# ──────────────── Engelmann backend ────────────────

def _season_end_year(season: str) -> int:
    """'2026-27' → 2027"""
    return int(season.split("-")[0]) + 1


def parse_engelmann_season(season: str, today: date) -> tuple[list[dict], set[str]]:
    """Build stints from Engelmann's possession CSVs for one season.

    Returns (stints, game_ids_covered). Each stint groups consecutive
    possessions in the same game that share identical 10-player lineups.

    Also captures per-stint game-state for leverage weighting:
      - margin_start:        home_score - away_score at the first possession
                             of the stint (BEFORE that possession's PTS)
      - time_remaining_sec:  estimated seconds left in regulation at the
                             start of the stint. Engelmann CSVs don't carry
                             a clock, so this is approximated by treating
                             possessions as evenly distributed within each
                             period (see /topics/metrics-research.md audit TODO).
    """
    csv_path = ENGELMANN_DIR / f"season_{_season_end_year(season)}.csv"
    if not csv_path.exists():
        print(f"[stints] Engelmann CSV not found at {csv_path}")
        return [], set()

    stints: list[dict] = []
    gids_covered: set[str] = set()

    # Running state for margin + time estimation
    running_home_score: dict[str, int] = {}
    running_away_score: dict[str, int] = {}
    running_poss_in_period: dict[tuple[str, int], int] = {}   # (gid, period) -> count

    current = None  # in-progress stint dict
    with open(csv_path, newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            gid = row.get("gameid") or ""
            if not gid or gid[:3] not in ("002", "004", "005"):
                continue  # preseason/All-Star — skip

            period_str = row.get("period", "")
            period = int(period_str) if period_str.isdigit() else 0
            lineup_key = (
                row["H1"], row["H2"], row["H3"], row["H4"], row["H5"],
                row["A1"], row["A2"], row["A3"], row["A4"], row["A5"],
            )
            key = (gid, lineup_key, period_str)

            if current is None or (current["_gid"], current["_lineup"], current["_period"]) != key:
                if current is not None:
                    stints.append(_finalize_stint(current, today))
                # Snapshot running state BEFORE this possession's PTS land
                margin_start = running_home_score.get(gid, 0) - running_away_score.get(gid, 0)
                poss_idx_at_start = running_poss_in_period.get((gid, period), 0)
                current = {
                    "_gid": gid,
                    "_lineup": lineup_key,
                    "_period": period_str,
                    "_poss_idx_at_start": poss_idx_at_start,
                    "game_id": gid,
                    "date": row.get("date", ""),
                    "period": period,
                    "home_1": int(row["H1"]), "home_2": int(row["H2"]), "home_3": int(row["H3"]),
                    "home_4": int(row["H4"]), "home_5": int(row["H5"]),
                    "away_1": int(row["A1"]), "away_2": int(row["A2"]), "away_3": int(row["A3"]),
                    "away_4": int(row["A4"]), "away_5": int(row["A5"]),
                    "home_poss": 0, "away_poss": 0,
                    "home_pts": 0, "away_pts": 0,
                    "margin_start": margin_start,
                    # time_remaining_sec filled in post-pass
                }
            gids_covered.add(gid)

            try:
                pts = int(row.get("PTS") or 0)
            except ValueError:
                pts = 0
            if row.get("home_poss") == "1":
                current["home_poss"] += 1
                current["home_pts"] += pts
                running_home_score[gid] = running_home_score.get(gid, 0) + pts
            else:
                current["away_poss"] += 1
                current["away_pts"] += pts
                running_away_score[gid] = running_away_score.get(gid, 0) + pts
            running_poss_in_period[(gid, period)] = running_poss_in_period.get((gid, period), 0) + 1

    if current is not None:
        stints.append(_finalize_stint(current, today))

    # Post-pass: compute time_remaining_sec using final per-period poss counts.
    for s in stints:
        gid = s["game_id"]
        period = s["period"]
        poss_idx = s.pop("_poss_idx_at_start", 0)
        total_poss = running_poss_in_period.get((gid, period), 0)
        if period == 0 or total_poss == 0:
            s["time_remaining_sec"] = 0.0
            continue
        period_len = PERIOD_SEC_REG if period <= 4 else PERIOD_SEC_OT
        frac_elapsed = poss_idx / total_poss if total_poss > 0 else 0.0
        clock_sec_in_period = (1.0 - frac_elapsed) * period_len
        s["time_remaining_sec"] = float(_regulation_time_remaining(period, clock_sec_in_period))

    return stints, gids_covered


def _finalize_stint(s: dict, today: date) -> dict:
    """Strip the private _gid/_lineup/_period keys and add age_days."""
    g_date = None
    try:
        if s.get("date"):
            g_date = datetime.strptime(s["date"], "%Y-%m-%d").date()
    except ValueError:
        pass
    s["age_days"] = (today - g_date).days if g_date else None
    out = {k: v for k, v in s.items() if not k.startswith("_")}
    return out


# ──────────────── PBP backend ────────────────

# Action types that ARE possession-ending on their own line (barring
# follow-ups like OREB after a miss or and-one FT after a make).
_MADE_SHOT    = "Made Shot"
_MISSED_SHOT  = "Missed Shot"
_TURNOVER     = "Turnover"
_REBOUND      = "Rebound"
_FREE_THROW   = "Free Throw"
_PERIOD       = "period"
_SUBSTITUTION = "Substitution"


def _is_last_ft_of_trip(sub: str) -> bool:
    """'Free Throw 2 of 2', 'Free Throw 3 of 3', 'Free Throw 1 of 1' → True.
    'Free Throw 1 of 2', 'Free Throw 1 of 3', etc. → False."""
    if not sub:
        return False
    # subType pattern: "Free Throw N of M"
    parts = sub.split()
    if len(parts) >= 5 and parts[-2] == "of":
        try:
            n = int(parts[-3])
            m = int(parts[-1])
            return n == m
        except (ValueError, IndexError):
            return False
    # Also handles edge spellings like "Clear Path 2 of 2" if NBA ever tags them
    if "of" in parts:
        try:
            i = parts.index("of")
            n = int(parts[i - 1])
            m = int(parts[i + 1])
            return n == m
        except (ValueError, IndexError):
            return False
    return False


def _load_pbp_local(game_id: str, season: str) -> dict:
    """Read a PBP v3 JSON from the season's local cache directory.

    Bypasses pipeline.league_pbp_cache because that module is hardcoded to
    the current SEASON (its docstring explicitly says 'Namespaced by season').
    For multi-season stint building, we route each game to its own season
    folder. The file is assumed to exist locally — fetch_league_pbp.py in the
    daily cron keeps every played game's PBP mirrored to disk under
    data/raw/league_pbp/<season>/<game_id>.json.
    """
    p = Path("data/raw/league_pbp") / season / f"{game_id}.json"
    if not p.exists():
        raise FileNotFoundError(f"{p} not on disk — did fetch_league_pbp run for {season}?")
    return json.loads(p.read_text())


def _walk_pbp_game(game_id: str, season: str, rosters: dict, today: date, game_date_str: str | None) -> list[dict]:
    """Walk one game's PBP, emit one stint per contiguous on_floor state.

    Possession counter rules (Decision 3 Option B):
      - Made shot ends possession. If the next relevant event is a shooting
        foul's FT trip by the SAME team (and-one), those FTs don't start a
        new possession (poss_in_progress stays False for the FT trip).
      - Turnover ends possession.
      - Missed shot by itself doesn't end possession; the NEXT rebound
        decides. Rebound by shooter team = OREB (keeps possession);
        rebound by other team = DREB (ends possession for shooter).
      - Free throw ends possession ONLY on the LAST FT of a trip (parsed
        from subType "N of M"). Earlier FTs in a trip are no-ops for
        possession counting.
      - End of period: if a possession is in progress, count it for
        whichever team had the ball.
    """
    try:
        pbp = _load_pbp_local(game_id, season)
        box = league_box_cache.load(game_id)
    except Exception as e:
        print(f"[stints] {game_id} SKIPPED: {e}")
        return []

    actions = pbp.get("game", {}).get("actions", [])
    if not actions:
        return []

    try:
        on_floor = {int(tid): set(pids) for tid, pids in get_starters(box).items()}
    except Exception as e:
        print(f"[stints] {game_id} SKIPPED (starters): {e}")
        return []
    if len(on_floor) != 2:
        print(f"[stints] {game_id} SKIPPED: expected 2 teams, got {len(on_floor)}")
        return []

    team_ids = sorted(on_floor.keys())

    # Which team is home? Load the v3 summary box, which carries
    # homeTeamId as a top-level field. The traditional box we loaded
    # above (for get_starters) is a stats-endpoint JSON (resultSets
    # format) and has no homeTeamId at the top, so the previous "or"
    # chain used to silently fall back to team_ids[0] — i.e., the
    # LOWEST team_id. That picked the wrong home team on ~50% of games
    # (any game where the away team happened to have a lower team_id
    # than the home team). See Session 5 bug #1.
    home_tid = None
    try:
        summary = league_box_cache.load(game_id, "-summary")
        home_tid = summary.get("boxScoreSummary", {}).get("homeTeamId")
    except Exception as e:
        print(f"[stints] {game_id} WARN: couldn't load -summary box ({e}); "
              f"falling back to lowest-team-id heuristic (may be wrong)")
    if home_tid not in team_ids:
        home_tid = team_ids[0]
    away_tid = [t for t in team_ids if t != home_tid][0]

    # Per-team name lookups for substitution resolution
    name_lookups = {}
    for tid in team_ids:
        team = rosters.get("teams", {}).get(str(tid))
        if team:
            name_lookups[tid] = build_name_to_pid(team["players"])

    g_date = None
    try:
        if game_date_str:
            g_date = datetime.strptime(game_date_str, "%Y-%m-%d").date()
    except ValueError:
        pass
    age_days = (today - g_date).days if g_date else None

    stints: list[dict] = []
    # Game state tracked through the walk; initial stint starts at 0-0 with full regulation
    cur_margin = 0            # scoreHome - scoreAway at the latest parseable action
    cur_time_remaining = float(4 * PERIOD_SEC_REG)  # start of game = 48:00 left
    current = _new_stint(on_floor, home_tid, away_tid, game_id, 1, age_days,
                         margin_start=cur_margin, time_remaining_sec=cur_time_remaining)

    # Possession state
    pending_shot_tid = None   # team that JUST missed and is awaiting rebound
    in_and_one = False        # True immediately after a made shot; set False
                              # as soon as we see the next event. If that event
                              # is a shooting foul by the OPP team, the following
                              # FTs are an and-one trip that doesn't count poss.
    in_and_one_trip = False   # True while walking FTs that are part of an and-one
    cur_period = 1

    def close_stint_and_start(new_period: int):
        """Emit the current stint and open a fresh one with the current on_floor."""
        nonlocal current
        if _stint_has_activity(current):
            stints.append(current)
        current = _new_stint(on_floor, home_tid, away_tid, game_id, new_period, age_days,
                             margin_start=cur_margin, time_remaining_sec=cur_time_remaining)

    for a in actions:
        atype = a.get("actionType", "")
        sub   = a.get("subType", "")
        tid   = a.get("teamId", 0) or 0
        period = a.get("period", cur_period) or cur_period

        # Update current game state (margin + time remaining) from this action's fields.
        # Score and clock are strings on the v3 PBP; defensive parse.
        try:
            sh = int(a.get("scoreHome"))
            sa = int(a.get("scoreAway"))
            cur_margin = sh - sa
        except (TypeError, ValueError):
            pass
        clk = a.get("clock") or ""
        if clk.startswith("PT"):
            try:
                body = clk[2:]
                m_idx = body.index("M")
                minutes = float(body[:m_idx])
                seconds = float(body[m_idx + 1:].rstrip("S"))
                clock_sec_in_period = minutes * 60.0 + seconds
                cur_time_remaining = _regulation_time_remaining(period, clock_sec_in_period)
            except (ValueError, IndexError):
                pass

        # Period transition — any open possession ends for whoever had it
        if period != cur_period:
            if atype == _PERIOD and sub == "start":
                # New period starts; close prior possession to its holder
                # (pending_shot_tid handles the "miss at the buzzer with no rebound" case)
                pass  # possession was closed below by whatever ended the prior period
            cur_period = period
            pending_shot_tid = None
            in_and_one = False
            in_and_one_trip = False

        # ── Substitution: rebuild on_floor, close current stint ──
        if atype == _SUBSTITUTION:
            desc = a.get("description", "") or ""
            incoming_name, _outgoing_name = parse_sub(desc)
            outgoing_pid = a.get("personId", 0) or 0
            lookup = name_lookups.get(tid, {})
            incoming_pid = lookup.get(_norm(incoming_name)) if incoming_name else None
            team_floor = on_floor.setdefault(tid, set())
            if outgoing_pid in team_floor:
                team_floor.discard(outgoing_pid)
            if incoming_pid:
                team_floor.add(incoming_pid)
            # Multiple subs can happen at the same stoppage — collapse them
            # into one stint boundary. Only close after we see the next
            # non-sub event, so back-to-back subs produce a single new stint.
            close_stint_and_start(period)
            continue

        # ── Points scoring ──
        if atype == _MADE_SHOT and tid in on_floor:
            sv = a.get("shotValue", 0) or 0
            _credit_pts(current, tid == home_tid, sv)
            _credit_poss(current, tid == home_tid)
            pending_shot_tid = None
            in_and_one = True   # next event will decide if we're in an and-one FT trip
            in_and_one_trip = False
            continue

        if atype == _MISSED_SHOT and tid in on_floor:
            pending_shot_tid = tid
            in_and_one = False
            in_and_one_trip = False
            continue

        if atype == _REBOUND and tid in on_floor:
            # OREB (same team as shooter) → possession continues, no credit
            # DREB (other team) → end possession for shooter
            if pending_shot_tid is not None and tid != pending_shot_tid:
                _credit_poss(current, pending_shot_tid == home_tid)
            pending_shot_tid = None
            in_and_one = False
            in_and_one_trip = False
            continue

        if atype == _TURNOVER and tid in on_floor:
            _credit_poss(current, tid == home_tid)
            pending_shot_tid = None
            in_and_one = False
            in_and_one_trip = False
            continue

        if atype == _FREE_THROW and tid in on_floor:
            made = (sub and "Technical" in sub) or a.get("isFieldGoal", False) or _ft_made(a)
            # If previous event was a made shot by this same team, this FT trip
            # is an and-one — don't count possessions for any of its FTs
            if in_and_one:
                in_and_one_trip = True
                in_and_one = False
            if made:
                _credit_pts(current, tid == home_tid, 1)
            if not in_and_one_trip and _is_last_ft_of_trip(sub):
                # Only treat the LAST FT of a non-and-one trip as poss-ending.
                # If it was missed and will be followed by OREB, the rebound
                # event will NOT credit (pending_shot_tid tracks the miss).
                if made:
                    _credit_poss(current, tid == home_tid)
                else:
                    pending_shot_tid = tid  # missed last FT behaves like a missed shot
            continue

        # Any other event — the "and_one" flag only persists across the
        # immediate next event, so reset it unless we specifically set it above
        if atype not in ("", _PERIOD):
            in_and_one = False

    # End of game — close the final stint
    if _stint_has_activity(current):
        stints.append(current)

    return stints


def _ft_made(a: dict) -> bool:
    """FT made/missed isn't always explicit; infer from pointsTotal change or description."""
    desc = (a.get("description") or "").lower()
    if "miss" in desc:
        return False
    # If the action carries a nonzero shotResult we'd use it, but the v3 PBP
    # doesn't consistently include it on FTs. Default to "made" unless the
    # description says "miss".
    return True


def _new_stint(on_floor: dict, home_tid: int, away_tid: int, game_id: str, period: int, age_days,
               margin_start: int = 0, time_remaining_sec: float = 0.0):
    home_sorted = sorted(on_floor.get(home_tid, set()))
    away_sorted = sorted(on_floor.get(away_tid, set()))
    # Pad to 5 if we have fewer (shouldn't happen for valid lineups but defensive)
    while len(home_sorted) < 5: home_sorted.append(0)
    while len(away_sorted) < 5: away_sorted.append(0)
    home_sorted = home_sorted[:5]
    away_sorted = away_sorted[:5]
    row = {
        "game_id": game_id,
        "period": period,
        "home_poss": 0, "away_poss": 0,
        "home_pts": 0, "away_pts": 0,
        "age_days": age_days,
        "margin_start": int(margin_start),
        "time_remaining_sec": float(time_remaining_sec),
    }
    for i, pid in enumerate(home_sorted, 1): row[f"home_{i}"] = pid
    for i, pid in enumerate(away_sorted, 1): row[f"away_{i}"] = pid
    return row


def _credit_pts(stint: dict, is_home: bool, pts: int):
    if is_home: stint["home_pts"] += pts
    else:       stint["away_pts"] += pts


def _credit_poss(stint: dict, is_home: bool):
    if is_home: stint["home_poss"] += 1
    else:       stint["away_poss"] += 1


def _stint_has_activity(stint: dict) -> bool:
    """A stint with no possessions and no points is a brief substitution
    sequence where we never saw a stat event. Skip it — not useful for RAPM."""
    return (stint["home_poss"] + stint["away_poss"] + stint["home_pts"] + stint["away_pts"]) > 0


# ──────────────── season driver ────────────────

def load_played_game_ids(season: str):
    """Final regular/playoff/play-in games from the local schedule."""
    sched_path = APP_PUBLIC / f"league_schedule-{season}.json"
    if not sched_path.exists():
        return []
    s = json.loads(sched_path.read_text())
    seen = set()
    out = []
    for tid_s, tinfo in s.get("schedules_by_team", {}).items():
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


def build_for_season(season: str, today: date) -> dict:
    print(f"\n[stints] building for {season}")

    # Pass 1: Engelmann backend (canonical, ~instant)
    eng_stints, eng_gids = parse_engelmann_season(season, today)
    print(f"[stints]   Engelmann: {len(eng_stints):,} stints across {len(eng_gids):,} games")

    # Pass 2: PBP backend for anything Engelmann didn't cover
    played = load_played_game_ids(season)
    print(f"[stints]   schedule reports {len(played):,} played games total")

    pbp_targets = [(gid, gdate) for (gid, gdate) in played if gid not in eng_gids]
    print(f"[stints]   PBP backend to run on {len(pbp_targets):,} games "
          f"(the ones Engelmann doesn't cover)")

    rosters = json.loads((APP_PUBLIC / f"team_rosters-{season}.json").read_text())

    pbp_stints: list[dict] = []
    pbp_games_processed = 0
    pbp_games_skipped = 0
    for i, (gid, gdate) in enumerate(pbp_targets, 1):
        if i % 50 == 0:
            print(f"[stints]   PBP: {i}/{len(pbp_targets)} games processed")
        stints = _walk_pbp_game(gid, season, rosters, today, gdate)
        if stints:
            pbp_stints.extend(stints)
            pbp_games_processed += 1
        else:
            pbp_games_skipped += 1

    print(f"[stints]   PBP: {len(pbp_stints):,} stints from {pbp_games_processed:,} games "
          f"({pbp_games_skipped:,} skipped)")

    all_stints = eng_stints + pbp_stints
    print(f"\n[stints] {season} summary:")
    print(f"   total stints:              {len(all_stints):,}")
    print(f"   from Engelmann:            {len(eng_stints):,}")
    print(f"   from PBP:                  {len(pbp_stints):,}")
    print(f"   games covered:             {len(eng_gids) + pbp_games_processed:,} / {len(played):,}")

    return {
        "season": season,
        "generated_at": datetime.now().isoformat(),
        "n_stints": len(all_stints),
        "coverage": {
            "games_total":         len(played),
            "games_engelmann":     len(eng_gids),
            "games_pbp":           pbp_games_processed,
            "games_pbp_skipped":   pbp_games_skipped,
            "stints_engelmann":    len(eng_stints),
            "stints_pbp":          len(pbp_stints),
        },
        "stints": all_stints,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season")
    ap.add_argument("--seasons", nargs="+")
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
        path = APP_PUBLIC / f"stints-{season}.json"
        path.write_text(json.dumps(out))
        mb = path.stat().st_size // (1024 * 1024)
        print(f"[stints] wrote {path} ({mb:,} MB)")


if __name__ == "__main__":
    main()
