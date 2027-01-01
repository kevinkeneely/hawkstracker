"""
Compute per-team clutch stats from PBP v3.

Phase 2 ship 3 of claude/pbp-pipeline-plan.md. Walks the same PBP as
transform_pbp_clutch (per-player) and transform_pbp_lineups (per 5-man)
but aggregates per TEAM. Output is a single league-wide file keyed by
team_id with OffRtg / DefRtg / NetRtg / Pace / clutch W-L + league rank.

Clutch filter = NBA standard: period >= 4, clock <= 5:00, |margin| <= 5.

Output shape (app/public/team_clutch-<SEASON>.json):
  {
    "season": "...",
    "generated_at": "...",
    "games_processed": N,
    "definition": "NBA standard: ...",
    "teams": {
      "<team_id>": {
        "clutch_games": N,      # games where this team hit the clutch window
        "clutch_wins": W,       # games won
        "clutch_losses": L,     # games lost
        "pts_for": X, "pts_against": Y,
        "poss_off": X.X, "poss_def": X.X,
        "fgm_for": ..., "fga_for": ..., etc.  (same shape as lineup entries)
        "off_rtg": 110.5, "def_rtg": 108.2, "net_rtg": 2.3,
        "pace": 95.1,
        "plus_minus": 12,
        "net_rank": 6           # 1 = best NetRtg among 30 teams
      },
      ...
    }
  }

Reuses pipeline.pbp_events for shared helpers. No lineup state needed
(we aggregate at the team level, not per 5-man combination).

Possible later enhancement (Dec 25 note): add percentile coloring to the
frontend widget. Would need a parallel per-stat distribution in the
output, OR frontend computes pctiles across the 30 teams at render time.
Not blocking for v1.
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from pipeline import league_box_cache, league_pbp_cache
from pipeline.config import SEASON
from pipeline.pbp_events import (
    parse_clock,
    get_starters,
    collect_played_games,
    CLUTCH_PERIOD_MIN,
    CLUTCH_CLOCK_S_MAX,
    CLUTCH_MARGIN_MAX,
    NBA_TEAM_IDS,
)

LEAGUE_SCHEDULE_PATH = Path(f"app/public/league_schedule-{SEASON}.json")
OUT_PATH = Path(f"app/public/team_clutch-{SEASON}.json")


def new_team_bucket():
    """Fresh accumulator for one team's clutch stats across the season."""
    return {
        "clutch_games": 0,
        "clutch_seconds": 0,   # real clutch-window time (not 5min/game approx)
        "clutch_wins": 0,
        "clutch_losses": 0,
        "pts_for": 0, "pts_against": 0,
        "fgm_for": 0, "fga_for": 0, "fg3m_for": 0, "fg3a_for": 0,
        "ftm_for": 0, "fta_for": 0,
        "oreb_for": 0, "dreb_for": 0,
        "tov_for": 0,
        "opp_fgm": 0, "opp_fga": 0, "opp_fg3m": 0, "opp_fg3a": 0,
        "opp_ftm": 0, "opp_fta": 0,
        "opp_oreb": 0, "opp_dreb": 0,
        "opp_tov": 0,
    }


def process_game(game_id, teams, season):
    """Walk one game's PBP, update team buckets in place for both teams.
    Returns True on success, False on skip."""
    try:
        pbp = league_pbp_cache.load(game_id, season=season)
        box = league_box_cache.load(game_id)
    except Exception as e:
        print(f"[team-clutch] {game_id} SKIPPED: {e}")
        return False

    actions = pbp.get("game", {}).get("actions", [])
    if not actions:
        return False

    try:
        starters = get_starters(box)
    except Exception as e:
        print(f"[team-clutch] {game_id} SKIPPED: {e}")
        return False
    team_ids = list(starters.keys())
    if len(team_ids) != 2:
        return False

    # Local per-game accumulators (we roll into the season buckets only
    # at the end, so we can tell if this team actually hit the clutch
    # window in this game).
    local = {tid: new_team_bucket() for tid in team_ids}
    prev_home, prev_away = 0, 0
    had_clutch = {tid: False for tid in team_ids}

    # For clutch-seconds tracking: at each event, if the prior interval
    # was in clutch, credit elapsed time to both teams.
    last_period = None
    last_clock_s = None
    was_in_clutch = False
    # For rebound O/D attribution — the team that just missed.
    prev_missed_shot_team = None

    for a in actions:
        period = a.get("period", 0)
        clock_s = parse_clock(a.get("clock", "PT00M00.00S"))
        action_type = a.get("actionType", "")
        tid = a.get("teamId", 0) or 0
        desc = a.get("description", "") or ""

        margin_before = abs(prev_home - prev_away)
        in_clutch = (
            period >= CLUTCH_PERIOD_MIN
            and clock_s <= CLUTCH_CLOCK_S_MAX
            and margin_before <= CLUTCH_MARGIN_MAX
        )

        # Credit elapsed time (since last event in same period) to both
        # teams if the prior interval was in clutch.
        if was_in_clutch and last_period == period:
            delta = last_clock_s - clock_s
            if delta > 0:
                for t in team_ids:
                    local[t]["clutch_seconds"] += delta
                    had_clutch[t] = True

        if in_clutch and tid in local:
            opp_tid = [t for t in team_ids if t != tid][0]
            b_my = local[tid]
            b_opp = local[opp_tid]
            had_clutch[tid] = True
            had_clutch[opp_tid] = True

            if action_type == "Made Shot":
                sv = a.get("shotValue", 0) or 0
                b_my["pts_for"] += sv; b_opp["pts_against"] += sv
                b_my["fgm_for"] += 1; b_my["fga_for"] += 1
                b_opp["opp_fgm"] += 1; b_opp["opp_fga"] += 1
                if sv == 3:
                    b_my["fg3m_for"] += 1; b_my["fg3a_for"] += 1
                    b_opp["opp_fg3m"] += 1; b_opp["opp_fg3a"] += 1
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
                # Determine O vs D via prev_missed_shot_team tracking
                # (same deterministic approach as transform_pbp_lineups).
                # If rebounder's team matches the team that just missed,
                # it's an offensive rebound; otherwise defensive.
                if prev_missed_shot_team == tid:
                    b_my["oreb_for"] += 1
                    b_opp["opp_oreb"] += 1
                else:
                    b_my["dreb_for"] += 1
                    b_opp["opp_dreb"] += 1

        try:
            prev_home = int(a.get("scoreHome") or prev_home)
            prev_away = int(a.get("scoreAway") or prev_away)
        except (ValueError, TypeError):
            pass

        was_in_clutch = in_clutch
        last_period = period
        last_clock_s = clock_s

        # Track prev missed-shot team for rebound O/D attribution.
        # Consumed on the next Rebound event.
        import re as _re
        if action_type == "Missed Shot":
            prev_missed_shot_team = tid
        elif action_type == "Free Throw" and "PTS)" not in desc:
            m = _re.search(r"Free Throw (\d+) of (\d+)", desc)
            if m and m.group(1) == m.group(2):
                prev_missed_shot_team = tid
        elif action_type == "Rebound":
            prev_missed_shot_team = None  # consumed

    # Final score from the last event to determine W/L
    final_home = prev_home
    final_away = prev_away

    # The boxscore's TeamStats resultSet tells us which teamId is home.
    ts = next((r for r in box["resultSets"] if r["name"] == "TeamStats"), None)
    home_team_id = None
    if ts:
        h = ts["headers"]
        tid_idx = h.index("TEAM_ID")
        # TeamStats has 2 rows, one per team; row order isn't guaranteed
        # to put home first. Use 'TEAM_CITY_STATE' or similar... actually
        # just use PlayerStats; it carries TEAM_ABBREVIATION with home
        # vs road implicit in schedule. Simpler: the box score's game
        # metadata somewhere. For v1, infer from PBP location field 'h'/'v'.
        # Walk a few events and find one with explicit location.
        for a in actions:
            loc = a.get("location")
            if loc in ("h", "v") and a.get("teamId"):
                if loc == "h":
                    home_team_id = a["teamId"]
                else:
                    # This event is by the away team
                    away_tid = a["teamId"]
                    home_team_id = [t for t in team_ids if t != away_tid][0]
                break

    # Roll per-game local into the season-level teams dict
    for tid, b_local in local.items():
        if not had_clutch[tid]:
            continue  # team didn't hit the clutch window this game
        b = teams.setdefault(tid, new_team_bucket())
        for k in b_local:
            if k in ("clutch_games", "clutch_wins", "clutch_losses"):
                continue
            b[k] += b_local[k]
        b["clutch_games"] += 1
        # clutch_seconds already summed via the generic loop above
        # W/L based on final score
        if home_team_id is not None and final_home != final_away:
            team_won = (
                (tid == home_team_id and final_home > final_away)
                or (tid != home_team_id and final_away > final_home)
            )
            if team_won:
                b["clutch_wins"] += 1
            else:
                b["clutch_losses"] += 1

    return True


def finalize(teams, rosters):
    """Compute derived metrics + league ranks."""
    out = {}
    for tid, b in teams.items():
        if str(tid) not in NBA_TEAM_IDS:
            continue  # skip exhibition/preseason buckets
        poss_off = b["fga_for"] + 0.44 * b["fta_for"] + b["tov_for"] - b["oreb_for"]
        poss_def = b["opp_fga"] + 0.44 * b["opp_fta"] + b["opp_tov"] - b["opp_oreb"]
        off_rtg = (b["pts_for"] / poss_off * 100) if poss_off > 0 else None
        def_rtg = (b["pts_against"] / poss_def * 100) if poss_def > 0 else None
        net_rtg = (off_rtg - def_rtg) if (off_rtg is not None and def_rtg is not None) else None
        # Pace: possessions per 48 minutes, derived from REAL clutch
        # seconds tracked during the walk (not a 5-min-per-game approx).
        clutch_min = b["clutch_seconds"] / 60.0
        pace = (
            ((poss_off + poss_def) / 2) / clutch_min * 48
            if clutch_min > 0 else None
        )

        out[str(tid)] = {
            "clutch_games": b["clutch_games"],
            "clutch_min": round(b["clutch_seconds"] / 60.0, 1),
            "clutch_wins": b["clutch_wins"],
            "clutch_losses": b["clutch_losses"],
            "pts_for": b["pts_for"],
            "pts_against": b["pts_against"],
            "poss_off": round(poss_off, 1),
            "poss_def": round(poss_def, 1),
            "fgm_for": b["fgm_for"], "fga_for": b["fga_for"],
            "fg3m_for": b["fg3m_for"], "fg3a_for": b["fg3a_for"],
            "ftm_for": b["ftm_for"], "fta_for": b["fta_for"],
            "oreb_for": b["oreb_for"], "dreb_for": b["dreb_for"],
            "tov_for": b["tov_for"],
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
            "net_rank": None,  # filled in next pass
        }

    # League rank by net_rtg (1 = best). Teams with null net_rtg get no rank.
    ranked = sorted(
        [t for t in out.values() if t["net_rtg"] is not None],
        key=lambda t: -t["net_rtg"],
    )
    for i, entry in enumerate(ranked, 1):
        entry["net_rank"] = i

    return out


def run(season: str = SEASON):
    # Session 14: per-call season override so --season can backfill 2024-25.
    # Module-level paths above still default to config.SEASON for back-compat.
    league_schedule_path = Path(f"app/public/league_schedule-{season}.json")
    out_path = Path(f"app/public/team_clutch-{season}.json")
    if not league_schedule_path.exists():
        raise FileNotFoundError(f"{league_schedule_path} missing")

    schedule = json.loads(league_schedule_path.read_text())
    game_ids = [g["game_id"] for g in collect_played_games(schedule)]
    print(f"[team-clutch] {len(game_ids)} games to process")

    teams = {}
    processed = 0
    skipped = 0
    for i, gid in enumerate(game_ids, 1):
        if i % 100 == 0:
            print(f"[team-clutch] ({i}/{len(game_ids)})")
        if process_game(gid, teams, season):
            processed += 1
        else:
            skipped += 1

    finalized = finalize(teams, None)
    output = {
        "season": season,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "games_processed": processed,
        "games_skipped": skipped,
        "definition": "NBA standard: last 5:00 of Q4/OT, |margin| <= 5",
        "teams": finalized,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(output, indent=2))
    print(f"[team-clutch] wrote {out_path} — {len(finalized)} teams")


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
