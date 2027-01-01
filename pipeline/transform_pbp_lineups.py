"""
Compute per-lineup stats (OffRtg / DefRtg / NetRtg / Pace / +/-) from PBP v3.

Phase 2 ship 2 of claude/pbp-pipeline-plan.md. Builds the full 5-man
lineup state reconstruction that Ship 1's per-player on-floor tracking
deferred, and emits two output files from a single pass:

  - app/public/lineup-<SEASON>.json        — full-game lineup stats
  - app/public/lineup_clutch-<SEASON>.json — clutch-window-filtered subset

Clutch filter is the same NBA-standard window Ship 1 uses: period >= 4,
clock <= 5:00, |margin_before_event| <= 5.

Output shape (per file):
  {
    "season": "...",
    "generated_at": "...",
    "games_processed": N,
    "qualified_min_seconds": 300 (general) or 60 (clutch),
    "teams": {
      "<team_id>": [
        {
          "lineup_id": "1629638,1630168,1630700,1641705,1642484",  # sorted csv of player_ids
          "player_ids": [1629638, 1630168, 1630700, 1641705, 1642484],
          "names": ["Alexander-Walker", "Okongwu", "Daniels", "Wembanyama", "Dennis"],
          "min": 12.3,
          "poss_off": 25, "poss_def": 27,
          "pts_for": 30, "pts_against": 25,
          "fgm_for": 11, "fga_for": 22, "fg3m_for": 3, "fg3a_for": 8,
          "ftm_for": 5, "fta_for": 6, "oreb_for": 4, "dreb_for": 12,
          "ast_for": 7, "stl_for": 2, "blk_for": 1, "tov_for": 3,
          "opp_fgm": 10, "opp_fga": 24, "opp_fg3m": 2, "opp_fg3a": 7,
          "opp_ftm": 3, "opp_fta": 4, "opp_oreb": 3, "opp_dreb": 15,
          "opp_tov": 4,
          "off_rtg": 120.0, "def_rtg": 92.6, "net_rtg": 27.4,
          "pace": 95.2, "plus_minus": 5,
          "qualified": true
        },
        ...
      ]
    }
  }

Possession counting uses the Basketball-Reference formula:
  possessions = FGA + 0.44*FTA + TOV - OREB
Tracked per lineup per side (offense/defense).

Rebound attribution (O vs D): tracked via prev_missed_shot_team. If the
rebounder's team matches the team that just missed, it's an OREB;
otherwise DREB. Reliable because rebounds always follow a missed shot
or missed FT.

Qualified flag: soft threshold (300s for general, 60s for clutch) so
the frontend can filter without needing a pipeline rerun to change
the display cutoff.
"""
import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from pipeline import league_box_cache, league_pbp_cache
from pipeline.config import SEASON
from pipeline.pbp_events import (
    parse_clock,
    parse_sub,
    _norm,
    build_name_to_pid,
    get_starters,
    collect_played_games,
    CLUTCH_PERIOD_MIN,
    CLUTCH_CLOCK_S_MAX,
    CLUTCH_MARGIN_MAX,
)

LEAGUE_SCHEDULE_PATH = Path(f"app/public/league_schedule-{SEASON}.json")
ROSTERS_PATH = Path(f"app/public/team_rosters-{SEASON}.json")
OUT_LINEUP_CLUTCH = Path(f"app/public/lineup_clutch-{SEASON}.json")

# Soft qualifier thresholds. Frontend decides display filter; pipeline
# just stamps a boolean so no rerun is needed to change cutoffs.
MIN_CLUTCH_QUALIFIED_SECONDS = 60    # 1 MIN for clutch lineup

# Pre-compiled regex for assist parsing
_AST_RE = re.compile(r"\(([^()]+?)\s+\d+\s+AST\)")


def make_lineup_id(pids):
    """Stable canonical ID for a 5-man combination: sorted CSV of ints."""
    return ",".join(str(x) for x in sorted(pids))


def new_bucket():
    """Fresh accumulator for one (team, lineup) combination."""
    return {
        "min_seconds": 0,
        "pts_for": 0, "pts_against": 0,
        "fgm_for": 0, "fga_for": 0, "fg3m_for": 0, "fg3a_for": 0,
        "ftm_for": 0, "fta_for": 0,
        "oreb_for": 0, "dreb_for": 0,
        "ast_for": 0, "stl_for": 0, "blk_for": 0, "tov_for": 0,
        "opp_fgm": 0, "opp_fga": 0, "opp_fg3m": 0, "opp_fg3a": 0,
        "opp_ftm": 0, "opp_fta": 0,
        "opp_oreb": 0, "opp_dreb": 0,
        "opp_tov": 0,
    }


def process_game(game_id, rosters, lineups_clutch, season):
    """Walk one game's PBP, update lineups + lineups_clutch dicts in place.
    Both dicts are keyed {team_id: {lineup_id: bucket}}.
    Returns True on success, False on skip."""
    try:
        pbp = league_pbp_cache.load(game_id, season=season)
        box = league_box_cache.load(game_id)
    except Exception as e:
        print(f"[lineups] {game_id} SKIPPED: {e}")
        return False

    actions = pbp.get("game", {}).get("actions", [])
    if not actions:
        print(f"[lineups] {game_id} SKIPPED: empty actions")
        return False

    # Starting lineups (Q1)
    on_floor = {int(tid): set(pids) for tid, pids in get_starters(box).items()}
    if len(on_floor) != 2:
        print(f"[lineups] {game_id} SKIPPED: expected 2 teams, got {len(on_floor)}")
        return False
    team_ids = list(on_floor.keys())

    # Per-team name->pid lookup for sub resolution
    name_lookups = {}
    for tid in team_ids:
        team = rosters["teams"].get(str(tid))
        if team:
            name_lookups[tid] = build_name_to_pid(team["players"])

    # State ----
    prev_home, prev_away = 0, 0  # score BEFORE each event
    last_period = None
    last_clock_s = None
    was_in_clutch = False
    prev_missed_shot_team = None  # for rebound O/D attribution

    def bucket(target, tid, lid):
        return target.setdefault(tid, {}).setdefault(lid, new_bucket())

    def accumulate_time(period, clock_s):
        """Credit elapsed time since last tick to BOTH teams' current
        lineups. Only accumulates within the same period (period
        boundaries reset the tick)."""
        if last_period is None or last_period != period:
            return
        delta = last_clock_s - clock_s
        if delta <= 0:
            return
        if not was_in_clutch:
            return
        for tid in team_ids:
            lid = make_lineup_id(on_floor[tid])
            bucket(lineups_clutch, tid, lid)["min_seconds"] += delta

    for a in actions:
        period = a.get("period", 0)
        clock_s = parse_clock(a.get("clock", "PT00M00.00S"))
        action_type = a.get("actionType", "")
        tid = a.get("teamId", 0) or 0
        pid = a.get("personId", 0) or 0
        desc = a.get("description", "") or ""

        # Clutch state from PRE-event margin
        margin_before = abs(prev_home - prev_away)
        in_clutch = (
            period >= CLUTCH_PERIOD_MIN
            and clock_s <= CLUTCH_CLOCK_S_MAX
            and margin_before <= CLUTCH_MARGIN_MAX
        )

        # Accumulate elapsed time BEFORE updating the floor (so the time
        # is credited to whoever was on the floor over that interval)
        accumulate_time(period, clock_s)

        # ---- Substitution: update on_floor set ----
        if action_type == "Substitution":
            incoming_name, _outgoing_name = parse_sub(desc)
            outgoing_pid = pid
            lookup = name_lookups.get(tid, {})
            incoming_pid = lookup.get(_norm(incoming_name)) if incoming_name else None
            team_floor = on_floor.setdefault(tid, set())
            if outgoing_pid in team_floor:
                team_floor.discard(outgoing_pid)
            if incoming_pid:
                team_floor.add(incoming_pid)

        # ---- Attribute stat events to both teams' current lineups ----
        if tid in on_floor and action_type != "Substitution":
            opp_tid = [t for t in team_ids if t != tid][0]
            lid = make_lineup_id(on_floor[tid])
            opp_lid = make_lineup_id(on_floor[opp_tid])

            def credit(target):
                b_my = bucket(target, tid, lid)
                b_opp = bucket(target, opp_tid, opp_lid)

                if action_type == "Made Shot":
                    sv = a.get("shotValue", 0) or 0
                    b_my["pts_for"] += sv; b_opp["pts_against"] += sv
                    b_my["fgm_for"] += 1; b_my["fga_for"] += 1
                    b_opp["opp_fgm"] += 1; b_opp["opp_fga"] += 1
                    if sv == 3:
                        b_my["fg3m_for"] += 1; b_my["fg3a_for"] += 1
                        b_opp["opp_fg3m"] += 1; b_opp["opp_fg3a"] += 1
                    # Assist (parsed from desc) credits the shooter's lineup
                    ast_m = _AST_RE.search(desc)
                    if ast_m:
                        b_my["ast_for"] += 1
                elif action_type == "Missed Shot":
                    sv = a.get("shotValue", 0) or 0
                    b_my["fga_for"] += 1
                    b_opp["opp_fga"] += 1
                    if sv == 3:
                        b_my["fg3a_for"] += 1
                        b_opp["opp_fg3a"] += 1
                elif action_type == "Free Throw":
                    b_my["fta_for"] += 1
                    b_opp["opp_fta"] += 1
                    if "PTS)" in desc:
                        b_my["ftm_for"] += 1; b_my["pts_for"] += 1
                        b_opp["opp_ftm"] += 1; b_opp["pts_against"] += 1
                elif action_type == "Turnover":
                    b_my["tov_for"] += 1
                    b_opp["opp_tov"] += 1
                elif action_type == "Rebound":
                    # Off vs Def determined by prev_missed_shot_team.
                    # If the rebounder's team just missed, this is their OREB.
                    # Otherwise it's a DREB (they corralled the opponent's miss).
                    if prev_missed_shot_team == tid:
                        b_my["oreb_for"] += 1
                        b_opp["opp_oreb"] += 1
                    else:
                        b_my["dreb_for"] += 1
                        b_opp["opp_dreb"] += 1
                elif action_type == "":
                    # Blank actionType = STEAL or BLOCK (NBA.com quirk).
                    # personId is the defender; team is the defender's team.
                    # Note: for our lineup accounting, steals/blocks are
                    # "for" stats of the defender's team.
                    if "STEAL" in desc:
                        b_my["stl_for"] += 1
                    elif "BLOCK" in desc:
                        b_my["blk_for"] += 1

            if in_clutch:
                credit(lineups_clutch)

        # ---- Update rebound-attribution state ----
        if action_type == "Missed Shot":
            prev_missed_shot_team = tid
        elif action_type == "Free Throw" and "PTS)" not in desc:
            # Missed FT — only sets prev_missed_shot_team if it was the
            # LAST of its trip (otherwise the shooter gets another FT, no
            # rebound happens). Approximate: desc like "Free Throw 1 of 2"
            # vs "Free Throw 2 of 2" vs "Free Throw 1 of 1". Only "last of"
            # misses lead to rebounds.
            if re.search(r"Free Throw (\d+) of (\d+)", desc):
                m = re.search(r"Free Throw (\d+) of (\d+)", desc)
                if m and m.group(1) == m.group(2):
                    prev_missed_shot_team = tid
        elif action_type == "Rebound":
            prev_missed_shot_team = None  # consumed

        # ---- Update running score AFTER this event ----
        try:
            prev_home = int(a.get("scoreHome") or prev_home)
            prev_away = int(a.get("scoreAway") or prev_away)
        except (ValueError, TypeError):
            pass

        # ---- Update tick for next event's time accumulation ----
        was_in_clutch = in_clutch
        last_period = period
        last_clock_s = clock_s

    return True


def finalize(lineups_raw, rosters, min_qualified_seconds):
    """Roll {team_id: {lineup_id: bucket}} into the final output shape with
    derived metrics (OffRtg / DefRtg / NetRtg / Pace / +/-)."""
    # Build a global player_id -> name lookup from rosters
    pid_to_name = {}
    for team in rosters["teams"].values():
        for p in team["players"]:
            pid_to_name[p["player_id"]] = p["name"].split()[-1]  # last name

    from pipeline.pbp_events import NBA_TEAM_IDS
    out_teams = {}
    for tid, team_lineups in lineups_raw.items():
        # Skip exhibition/preseason team buckets (e.g. London Lions = 50015).
        # They slip into the walker when an NBA team played a preseason game
        # against them — the game_id is included via the NBA team's schedule
        # bucket, so the PBP gets processed and both teams' lineups accumulate.
        if str(tid) not in NBA_TEAM_IDS:
            continue
        entries = []
        for lid, b in team_lineups.items():
            # Guard against empty or malformed lineup_ids that can appear
            # when PBP has a dropped/unresolved substitution leaving a
            # team momentarily with <5 on the floor. "".split(",") yields
            # [""] which would crash the int-parse below.
            if not lid or "" in lid.split(","):
                continue
            pids = [int(x) for x in lid.split(",")]
            # Skip non-5-man lineups (same root cause as above — dropped/
            # unresolved subs leave 4 or 6 on floor briefly).
            if len(pids) != 5:
                continue

            poss_off = b["fga_for"] + 0.44 * b["fta_for"] + b["tov_for"] - b["oreb_for"]
            poss_def = b["opp_fga"] + 0.44 * b["opp_fta"] + b["opp_tov"] - b["opp_oreb"]

            off_rtg = (b["pts_for"] / poss_off * 100) if poss_off > 0 else None
            def_rtg = (b["pts_against"] / poss_def * 100) if poss_def > 0 else None
            net_rtg = (off_rtg - def_rtg) if (off_rtg is not None and def_rtg is not None) else None

            min_val = b["min_seconds"] / 60.0
            pace = (
                ((poss_off + poss_def) / 2) / (b["min_seconds"] / 60.0) * 48
                if b["min_seconds"] > 0 else None
            )

            entries.append({
                "lineup_id": lid,
                "player_ids": pids,
                "names": [pid_to_name.get(p, "?") for p in pids],
                "min": round(min_val, 1),
                "poss_off": round(poss_off, 1),
                "poss_def": round(poss_def, 1),
                "pts_for": b["pts_for"],
                "pts_against": b["pts_against"],
                "fgm_for": b["fgm_for"], "fga_for": b["fga_for"],
                "fg3m_for": b["fg3m_for"], "fg3a_for": b["fg3a_for"],
                "ftm_for": b["ftm_for"], "fta_for": b["fta_for"],
                "oreb_for": b["oreb_for"], "dreb_for": b["dreb_for"],
                "ast_for": b["ast_for"], "stl_for": b["stl_for"],
                "blk_for": b["blk_for"], "tov_for": b["tov_for"],
                "opp_fgm": b["opp_fgm"], "opp_fga": b["opp_fga"],
                "opp_fg3m": b["opp_fg3m"], "opp_fg3a": b["opp_fg3a"],
                "opp_ftm": b["opp_ftm"], "opp_fta": b["opp_fta"],
                "opp_oreb": b["opp_oreb"], "opp_dreb": b["opp_dreb"],
                "opp_tov": b["opp_tov"],
                "off_rtg": round(off_rtg, 1) if off_rtg is not None else None,
                "def_rtg": round(def_rtg, 1) if def_rtg is not None else None,
                "net_rtg": round(net_rtg, 1) if net_rtg is not None else None,
                "pace": round(pace, 1) if pace is not None else None,
                "plus_minus": b["pts_for"] - b["pts_against"],
                "qualified": b["min_seconds"] >= min_qualified_seconds,
            })

        # Sort by MIN desc so heaviest lineups are first in the array
        entries.sort(key=lambda e: -e["min"])
        out_teams[str(tid)] = entries

    return out_teams


def run(season: str = SEASON):
    # Session 14: per-call season override so --season can backfill 2024-25.
    # Module-level paths above still default to config.SEASON for back-compat.
    league_schedule_path = Path(f"app/public/league_schedule-{season}.json")
    out_lineup_clutch = Path(f"app/public/lineup_clutch-{season}.json")
    rosters_path = Path(f"app/public/team_rosters-{season}.json")
    if not league_schedule_path.exists():
        raise FileNotFoundError(f"{league_schedule_path} missing")
    if not rosters_path.exists():
        raise FileNotFoundError(f"{rosters_path} missing")

    schedule = json.loads(league_schedule_path.read_text())
    rosters = json.loads(rosters_path.read_text())
    game_ids = [g["game_id"] for g in collect_played_games(schedule)]
    print(f"[lineups] {len(game_ids)} games to process")

    lineups_clutch = {}  # clutch-window subset only — full-game lineup
                         # stats are already available from the existing
                         # NBA.com-derived /lineups/<season>/<team_id>/
                         # files, so we don't duplicate them here.
    processed = 0
    skipped = 0
    for i, gid in enumerate(game_ids, 1):
        if i % 50 == 0:
            print(f"[lineups] ({i}/{len(game_ids)})")
        if process_game(gid, rosters, lineups_clutch, season):
            processed += 1
        else:
            skipped += 1

    finalized = finalize(lineups_clutch, rosters, MIN_CLUTCH_QUALIFIED_SECONDS)
    total_lineups = sum(len(v) for v in finalized.values())
    qualified = sum(sum(1 for e in v if e["qualified"]) for v in finalized.values())
    output = {
        "season": season,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "games_processed": processed,
        "games_skipped": skipped,
        "qualified_min_seconds": MIN_CLUTCH_QUALIFIED_SECONDS,
        "teams": finalized,
    }
    out_lineup_clutch.parent.mkdir(parents=True, exist_ok=True)
    out_lineup_clutch.write_text(json.dumps(output, indent=2))
    print(f"[lineups] wrote {out_lineup_clutch} — "
          f"{total_lineups} lineups ({qualified} qualified)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Transform PBP for a season.")
    parser.add_argument(
        "--season",
        default=SEASON,
        metavar="YYYY-YY",
        help=f"Season to transform (default: {SEASON} from pipeline.config).",
    )
    args = parser.parse_args()
    run(season=args.season)
