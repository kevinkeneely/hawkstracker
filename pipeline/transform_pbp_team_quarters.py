"""
Compute per-team per-quarter splits from PBP v3.

Phase 2 ship 4 of claude/pbp-pipeline-plan.md. Walks the same PBP as
transform_pbp_team_clutch but buckets events by period instead of
filtering by the clutch window. Writes one output file per season.

OT handling: all overtime periods (period >= 5) collapse into a single
"OT" bucket. Each OT is 5 min of game time; real elapsed seconds are
tracked via the walker so Pace math uses the actual OT minutes played
across the league, not an approximation. Teams with no OT games will
have an OT bucket populated with zeros.

Stat set (Decision Q — Dec 25, 2026): OFF / DEF / NET / Pace + raw
PTS / OPP_PTS + the Four Factors (eFG%, TOV%, OREB%, FTR). Full
"wall of numbers" treatment — a UI can pick which rows to show.

Output shape (app/public/team_quarters-<SEASON>.json):
  {
    "season": "...",
    "generated_at": "...",
    "games_processed": N,
    "teams": {
      "<team_id>": {
        "games": N,
        "quarters": {
          "Q1": { pts_for, pts_against, poss_off, poss_def, off_rtg, def_rtg,
                  net_rtg, pace, efg_pct, tov_pct, oreb_pct, ftr,
                  wins, losses, ties, net_rank },
          "Q2": {...},
          "Q3": {...},
          "Q4": {...},
          "OT": {... + games_with_ot: N}
        }
      },
      ...
    }
  }

Reuses pipeline.pbp_events for shared helpers. Possible later
enhancement (noted Dec 25): parallel per_player_quarters-<SEASON>.json
and lineup_quarters-<SEASON>.json outputs — the lineup state machine
from Ship 2 can be filtered by period cheaply. Deferred until the
Splits UI tab is designed, since team-level is the obvious starting
value.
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
    get_starters,
    collect_played_games,
    NBA_TEAM_IDS,
)

LEAGUE_SCHEDULE_PATH = Path(f"app/public/league_schedule-{SEASON}.json")
OUT_PATH = Path(f"app/public/team_quarters-{SEASON}.json")

# Period → bucket key. Anything >= 5 collapses into "OT".
QUARTERS = ("Q1", "Q2", "Q3", "Q4", "OT")

def period_to_bucket(period):
    if period == 1: return "Q1"
    if period == 2: return "Q2"
    if period == 3: return "Q3"
    if period == 4: return "Q4"
    if period >= 5: return "OT"
    return None


def new_quarter_bucket():
    """Fresh accumulator for one team's one-quarter stats across the season."""
    return {
        "seconds": 0,       # real elapsed game-time in this period across all games
        "pts_for": 0, "pts_against": 0,
        "fgm_for": 0, "fga_for": 0, "fg3m_for": 0, "fg3a_for": 0,
        "ftm_for": 0, "fta_for": 0,
        "oreb_for": 0, "dreb_for": 0,
        "tov_for": 0,
        "opp_fgm": 0, "opp_fga": 0, "opp_fg3m": 0, "opp_fg3a": 0,
        "opp_ftm": 0, "opp_fta": 0,
        "opp_oreb": 0, "opp_dreb": 0,
        "opp_tov": 0,
        "wins": 0, "losses": 0, "ties": 0,
        # OT-only: number of this team's games that reached overtime.
        "games_with_ot": 0,
    }


def new_team_bucket():
    """Fresh accumulator for one team (all quarters + game count)."""
    return {
        "games": 0,
        "quarters": {q: new_quarter_bucket() for q in QUARTERS},
    }


def process_game(game_id, teams, season):
    """Walk one game's PBP, update team buckets in place for both teams.
    Returns True on success, False on skip."""
    try:
        pbp = league_pbp_cache.load(game_id, season=season)
        box = league_box_cache.load(game_id)
    except Exception as e:
        print(f"[team-quarters] {game_id} SKIPPED: {e}")
        return False

    actions = pbp.get("game", {}).get("actions", [])
    if not actions:
        return False

    try:
        starters = get_starters(box)
    except Exception as e:
        print(f"[team-quarters] {game_id} SKIPPED: {e}")
        return False
    team_ids = list(starters.keys())
    if len(team_ids) != 2:
        return False

    # Per-game local accumulators, one per team per quarter. We roll into
    # season buckets only at the end so wins/losses can be decided on
    # per-period score diff.
    local = {tid: {q: new_quarter_bucket() for q in QUARTERS} for tid in team_ids}
    reached_ot = False
    prev_home, prev_away = 0, 0

    # For per-period score-diff tracking: snapshot score at the start of
    # each period, compare at the end.
    period_start_score = {}  # period -> (home, away)
    current_period = None

    # Clock / pace tracking: credit elapsed-in-period time to BOTH teams
    # between consecutive events in the same period.
    last_period = None
    last_clock_s = None

    # Rebound O/D attribution — the team that just missed.
    prev_missed_shot_team = None

    for a in actions:
        period = a.get("period", 0)
        clock_s = parse_clock(a.get("clock", "PT00M00.00S"))
        action_type = a.get("actionType", "")
        tid = a.get("teamId", 0) or 0
        desc = a.get("description", "") or ""

        q = period_to_bucket(period)
        if q is None:
            # Pre-period events (period 0) — skip. Score snapshots start at period 1.
            continue
        if q == "OT":
            reached_ot = True

        # Credit elapsed time (since last event in same period) to both teams.
        if last_period == period and last_clock_s is not None:
            delta = last_clock_s - clock_s
            if delta > 0:
                for t in team_ids:
                    local[t][q]["seconds"] += delta

        # Snapshot score at the start of a new period for W/L-per-quarter math.
        if period != current_period:
            period_start_score[period] = (prev_home, prev_away)
            current_period = period

        # Accumulate stats on the event's team / opponent.
        if tid in local:
            opp_tid = [t for t in team_ids if t != tid][0]
            b_my = local[tid][q]
            b_opp = local[opp_tid][q]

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
                if prev_missed_shot_team == tid:
                    b_my["oreb_for"] += 1
                    b_opp["opp_oreb"] += 1
                else:
                    b_my["dreb_for"] += 1
                    b_opp["opp_dreb"] += 1

        # Track score + period for the next iteration.
        try:
            prev_home = int(a.get("scoreHome") or prev_home)
            prev_away = int(a.get("scoreAway") or prev_away)
        except (ValueError, TypeError):
            pass
        last_period = period
        last_clock_s = clock_s

        # Prev missed-shot team for rebound O/D.
        if action_type == "Missed Shot":
            prev_missed_shot_team = tid
        elif action_type == "Free Throw" and "PTS)" not in desc:
            m = re.search(r"Free Throw (\d+) of (\d+)", desc)
            if m and m.group(1) == m.group(2):
                prev_missed_shot_team = tid
        elif action_type == "Rebound":
            prev_missed_shot_team = None

    # Infer home_team_id from the first event with a location field.
    home_team_id = None
    for a in actions:
        loc = a.get("location")
        if loc in ("h", "v") and a.get("teamId"):
            if loc == "h":
                home_team_id = a["teamId"]
            else:
                away_tid = a["teamId"]
                home_team_id = [t for t in team_ids if t != away_tid][0]
            break

    # Determine per-period W/L/T by comparing score deltas within each period.
    # For OT, use the combined pts_for/pts_against from the local OT bucket.
    final_home, final_away = prev_home, prev_away
    # End-of-period snapshots: every time a NEW period began, we recorded
    # period_start_score[period]. End-of-period = start of NEXT period
    # (or final score for the last period played).
    period_end_score = {}
    periods_played = sorted(period_start_score.keys())
    for i, p in enumerate(periods_played):
        if i + 1 < len(periods_played):
            period_end_score[p] = period_start_score[periods_played[i + 1]]
        else:
            period_end_score[p] = (final_home, final_away)

    for p in periods_played:
        q = period_to_bucket(p)
        if q is None:
            continue
        start_h, start_a = period_start_score[p]
        end_h, end_a = period_end_score[p]
        home_delta = end_h - start_h
        away_delta = end_a - start_a
        # Skip period 0 or anything where the delta is nonsensical
        if home_delta < 0 or away_delta < 0:
            continue
        if home_team_id is None:
            continue
        # For Q1-Q4 we record each period once (the periods list has them once).
        # For OT, we may iterate through multiple OT periods (5, 6, 7...). The
        # "OT" bucket's wins/losses count OT PERIOD outcomes, not whole OT
        # stretches — simpler and arguably more informative.
        for t in team_ids:
            if t == home_team_id:
                my_delta, opp_delta = home_delta, away_delta
            else:
                my_delta, opp_delta = away_delta, home_delta
            if my_delta > opp_delta:
                local[t][q]["wins"] += 1
            elif my_delta < opp_delta:
                local[t][q]["losses"] += 1
            else:
                local[t][q]["ties"] += 1

    # Roll per-game local into the season-level teams dict.
    for tid, qmap in local.items():
        b = teams.setdefault(tid, new_team_bucket())
        b["games"] += 1
        for q, b_local in qmap.items():
            b_season = b["quarters"][q]
            for k, v in b_local.items():
                if k == "games_with_ot":
                    continue
                b_season[k] += v
            if q == "OT" and reached_ot:
                b_season["games_with_ot"] += 1

    return True


def finalize(teams):
    """Compute derived metrics + per-quarter league ranks."""
    out = {}
    for tid, b in teams.items():
        if str(tid) not in NBA_TEAM_IDS:
            continue  # skip exhibition/preseason buckets

        quarters_out = {}
        for q in QUARTERS:
            qb = b["quarters"][q]
            poss_off = qb["fga_for"] + 0.44 * qb["fta_for"] + qb["tov_for"] - qb["oreb_for"]
            poss_def = qb["opp_fga"] + 0.44 * qb["opp_fta"] + qb["opp_tov"] - qb["opp_oreb"]
            off_rtg = (qb["pts_for"] / poss_off * 100) if poss_off > 0 else None
            def_rtg = (qb["pts_against"] / poss_def * 100) if poss_def > 0 else None
            net_rtg = (off_rtg - def_rtg) if (off_rtg is not None and def_rtg is not None) else None
            minutes = qb["seconds"] / 60.0
            pace = (((poss_off + poss_def) / 2) / minutes * 48) if minutes > 0 else None

            # Four Factors
            efg = ((qb["fgm_for"] + 0.5 * qb["fg3m_for"]) / qb["fga_for"]) if qb["fga_for"] > 0 else None
            tov_pct = (qb["tov_for"] / (qb["fga_for"] + 0.44 * qb["fta_for"] + qb["tov_for"])) \
                if (qb["fga_for"] + qb["fta_for"] + qb["tov_for"]) > 0 else None
            oreb_pct = (qb["oreb_for"] / (qb["oreb_for"] + qb["opp_dreb"])) \
                if (qb["oreb_for"] + qb["opp_dreb"]) > 0 else None
            ftr = (qb["fta_for"] / qb["fga_for"]) if qb["fga_for"] > 0 else None

            entry = {
                "pts_for": qb["pts_for"],
                "pts_against": qb["pts_against"],
                "poss_off": round(poss_off, 1),
                "poss_def": round(poss_def, 1),
                "minutes": round(minutes, 1),
                "off_rtg": round(off_rtg, 1) if off_rtg is not None else None,
                "def_rtg": round(def_rtg, 1) if def_rtg is not None else None,
                "net_rtg": round(net_rtg, 1) if net_rtg is not None else None,
                "pace": round(pace, 1) if pace is not None else None,
                "efg_pct": round(efg, 3) if efg is not None else None,
                "tov_pct": round(tov_pct, 3) if tov_pct is not None else None,
                "oreb_pct": round(oreb_pct, 3) if oreb_pct is not None else None,
                "ftr": round(ftr, 3) if ftr is not None else None,
                "wins": qb["wins"],
                "losses": qb["losses"],
                "ties": qb["ties"],
                "net_rank": None,  # filled below
            }
            if q == "OT":
                entry["games_with_ot"] = qb["games_with_ot"]
            quarters_out[q] = entry

        out[str(tid)] = {
            "games": b["games"],
            "quarters": quarters_out,
        }

    # Per-quarter league rank by net_rtg (1 = best). Teams with no data
    # in a given quarter get net_rank = None.
    for q in QUARTERS:
        entries = [(tid, t["quarters"][q]) for tid, t in out.items() if t["quarters"][q]["net_rtg"] is not None]
        entries.sort(key=lambda kv: -kv[1]["net_rtg"])
        for i, (tid, entry) in enumerate(entries, 1):
            entry["net_rank"] = i

    return out


def run(season: str = SEASON):
    # Session 14: per-call season override so --season can backfill 2024-25.
    # Module-level paths above still default to config.SEASON for back-compat.
    league_schedule_path = Path(f"app/public/league_schedule-{season}.json")
    out_path = Path(f"app/public/team_quarters-{season}.json")
    if not league_schedule_path.exists():
        raise FileNotFoundError(f"{league_schedule_path} missing")

    schedule = json.loads(league_schedule_path.read_text())
    game_ids = [g["game_id"] for g in collect_played_games(schedule)]
    print(f"[team-quarters] {len(game_ids)} games to process")

    teams = {}
    processed = 0
    skipped = 0
    for i, gid in enumerate(game_ids, 1):
        if i % 100 == 0:
            print(f"[team-quarters] ({i}/{len(game_ids)})")
        if process_game(gid, teams, season):
            processed += 1
        else:
            skipped += 1

    finalized = finalize(teams)
    output = {
        "season": season,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "games_processed": processed,
        "games_skipped": skipped,
        "teams": finalized,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(output, indent=2))
    print(f"[team-quarters] wrote {out_path} — {len(finalized)} teams, processed={processed} skipped={skipped}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Transform PBP per-quarter splits for a season.")
    parser.add_argument(
        "--season",
        default=SEASON,
        metavar="YYYY-YY",
        help=f"Season to transform (default: {SEASON} from pipeline.config).",
    )
    args = parser.parse_args()
    run(season=args.season)
