"""
Compute per-team event-sequence splits from PBP v3.

Phase 2 Ship 5 of claude/pbp-pipeline-plan.md. Detects classic chain
stats by walking each game's PBP with state across events, then
aggregates per team on both offense (your team scored this way) and
defense (opponent scored this way against you).

Chain types tracked (all six Decision-1 options, Dec 25, 2026):
  - transition_livetov: scoring possession within 8s of an opponent
    live-ball turnover (subType "Bad Pass" or "Lost Ball").
  - second_chance: points scored in a possession after one of your
    own team's offensive rebounds, until that possession ends.
  - off_turnovers: scoring possession within 8s of ANY opponent
    turnover (includes dead-ball — a superset of transition_livetov).
  - fast_break: any scoring possession within 8s of your possession
    starting, regardless of how you got the ball.
  - and_ones: made field goal + shooting foul + made first free throw
    on the next possession for the same team (3-point play or 4-point
    play depending on original shot value).
  - paint: made field goals with shotDistance <= 8ft (simple proxy
    for the NBA restricted area + interior paint).

Scope (Dec 25 Decisions):
  - X: Team-level only. Per-player + per-lineup variants are natural
    follow-ups once the Splits UI calls for drill-down.
  - Q: Expanded metrics — per-type count, pts, possessions (where
    applicable), PPP, FGM/FGA/FG% (where applicable), PLUS the
    defensive side (opponent's totals against you). League rank
    computed per metric at finalize time.
  - 1: Pipeline only — no UI in this ship.

Output shape (app/public/team_sequences-<SEASON>.json):
  {
    "season": "...",
    "generated_at": "...",
    "games_processed": N,
    "teams": {
      "<team_id>": {
        "games": N,
        "offense": {
          "transition_livetov": { "count": N, "pts": N, "fgm": N, "fga": N,
                                  "ppp": X.X, "fg_pct": X.XXX,
                                  "pts_rank": N, "fg_rank": N },
          "second_chance":     { ... },
          "off_turnovers":     { ... },
          "fast_break":        { ... },
          "and_ones":          { "count": N, "pts": N },
          "paint":             { "count": N, "pts": N, "fgm": N, "fga": N }
        },
        "defense": { ... same shape, opponent's totals vs. you }
      },
      ...
    }
  }

Reuses pipeline.pbp_events for shared helpers. Possession tracking is
inline here since it's more involved than the quarters walker.
"""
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
OUT_PATH = Path(f"app/public/team_sequences-{SEASON}.json")

LIVE_TOV_WINDOW_S = 8     # transition "run" window — opp TO → your score
FAST_BREAK_WINDOW_S = 8   # fast break = scored within 8s of possession start
# Paint rectangle in NBA xLegacy/yLegacy coords (tenths of feet).
# The key is 16 ft wide centered on the basket (so |x| ≤ 80) and extends
# from the baseline area (y ≈ -47.5, slightly behind the backboard) to
# the free-throw line (y ≈ 137.5). We widen slightly to catch tip-ins
# and put-backs that NBA rounds to integer-ft coords. Matches NBA.com's
# "Points in the Paint" definition much better than the old
# shotDistance <= 8ft proxy, which missed short jumpers in the key and
# included corner shots that are outside the paint.
PAINT_X_MAX = 80       # |xLegacy| ≤ 80 → within 8ft of center (16ft wide)
PAINT_Y_MIN = -50      # slightly behind basket to catch backboard tips
PAINT_Y_MAX = 140      # roughly free-throw line + small buffer

def shot_in_paint(action):
    """True if a shot event's coordinates fall inside the NBA paint rectangle."""
    x = action.get("xLegacy")
    y = action.get("yLegacy")
    if x is None or y is None:
        return False
    return (-PAINT_X_MAX <= x <= PAINT_X_MAX) and (PAINT_Y_MIN <= y <= PAINT_Y_MAX)

# TO subTypes that keep the ball live (steal-type turnovers). Everything
# else (offensive fouls, OOB, travels, shot-clock, etc.) stops play.
LIVE_TOV_SUBTYPES = {"Bad Pass", "Lost Ball"}

CHAIN_TYPES = (
    "transition_livetov",
    "second_chance",
    "off_turnovers",
    "fast_break",
    "and_ones",
    "paint",
)


def new_chain_bucket():
    return {
        "count": 0,     # occurrences
        "pts": 0,       # points scored in this situation
        "poss": 0,      # possessions used in this situation (for PPP, where applicable)
        "fgm": 0,
        "fga": 0,
    }


def new_team_bucket():
    return {
        "games": 0,
        "offense": {c: new_chain_bucket() for c in CHAIN_TYPES},
        "defense": {c: new_chain_bucket() for c in CHAIN_TYPES},
    }


def process_game(game_id, teams):
    """Walk one game's PBP, update team buckets in place."""
    try:
        pbp = league_pbp_cache.load(game_id)
        box = league_box_cache.load(game_id)
    except Exception as e:
        print(f"[team-sequences] {game_id} SKIPPED: {e}")
        return False

    actions = pbp.get("game", {}).get("actions", [])
    if not actions:
        return False

    try:
        starters = get_starters(box)
    except Exception as e:
        print(f"[team-sequences] {game_id} SKIPPED: {e}")
        return False
    team_ids = list(starters.keys())
    if len(team_ids) != 2:
        return False

    # Per-game accumulators keyed by team.
    local = {tid: new_team_bucket() for tid in team_ids}

    # State machine variables across the game walk.
    possession_team = None        # which team currently has the ball
    possession_start_s = None     # elapsed game seconds when it started (for fast-break)
    had_oreb_this_poss = {tid: False for tid in team_ids}   # second-chance eligibility
    pending_livetov_until_s = {tid: None for tid in team_ids}  # opponent's deadline to score
    pending_anytov_until_s  = {tid: None for tid in team_ids}  # kept for backward-compat; off_turnovers uses the boolean below instead
    # Possession-based off-TO detection: when opp commits a TO (any kind),
    # set this flag TRUE for the receiving team. Clears when the receiving
    # team's possession ends (made shot, made last FT, their own TO, DREB
    # that gives the ball to the other team). Replaces the 8-second window
    # which was too strict vs NBA.com's "next possession after TO".
    off_tov_poss = {tid: False for tid in team_ids}
    prev_missed_shot_team = None  # for rebound O/D attribution
    # And-one tracking: when a Made Shot is followed by a shooting foul on the
    # same scoring team's shooter, and then a made FT, it's an and-one.
    pending_andone = None         # {team, shot_value, shooter} — waiting for make+foul+FT chain
    period_cursor = None
    prev_period = None
    last_clock_s = None

    # Elapsed game seconds across periods (so pending windows can span a period
    # boundary cleanly). Each regulation period = 720s, OT = 300s.
    def period_elapsed_before(p):
        if p <= 4: return (p - 1) * 720
        return 4 * 720 + (p - 5) * 300

    def event_elapsed_s(period, clock_s):
        # Elapsed from game start = period_elapsed_before(period) + (period_len - clock_s)
        plen = 300 if period >= 5 else 720
        return period_elapsed_before(period) + (plen - clock_s)

    for a in actions:
        period = a.get("period", 0)
        if period <= 0:
            continue
        clock_s = parse_clock(a.get("clock", "PT00M00.00S"))
        action_type = a.get("actionType", "")
        sub_type = a.get("subType", "") or ""
        tid = a.get("teamId", 0) or 0
        desc = a.get("description", "") or ""
        now_s = event_elapsed_s(period, clock_s)

        # Reset possession at period boundaries. Start of period = no pending flags.
        if period != prev_period:
            possession_team = None
            possession_start_s = now_s
            for t in team_ids:
                had_oreb_this_poss[t] = False
                pending_livetov_until_s[t] = None
                pending_anytov_until_s[t] = None
                off_tov_poss[t] = False
            prev_missed_shot_team = None
            pending_andone = None
            prev_period = period

        if tid not in local:
            # Non-team events (e.g. game-level markers) — update period only.
            continue
        opp_tid = [t for t in team_ids if t != tid][0]
        b_my_off = local[tid]["offense"]
        b_my_def = local[tid]["defense"]
        b_opp_off = local[opp_tid]["offense"]
        b_opp_def = local[opp_tid]["defense"]

        # ── SCORING EVENTS ──────────────────────────────────────────
        if action_type == "Made Shot":
            sv = a.get("shotValue", 0) or 0

            # Attribution: tid scored. Opponent is the one the defense bucket
            # belongs to.
            b_my_off["transition_livetov"]["count"] += 0   # incremented below if match
            # Transition off opp live TO
            if pending_livetov_until_s[tid] is not None and now_s <= pending_livetov_until_s[tid]:
                b_my_off["transition_livetov"]["count"] += 1
                b_my_off["transition_livetov"]["pts"] += sv
                b_my_off["transition_livetov"]["fgm"] += 1
                b_my_off["transition_livetov"]["fga"] += 1
                b_opp_def["transition_livetov"]["count"] += 1
                b_opp_def["transition_livetov"]["pts"] += sv
                b_opp_def["transition_livetov"]["fgm"] += 1
                b_opp_def["transition_livetov"]["fga"] += 1
            # Any opp TO — possession-based: if this team's current possession
            # started from an opponent turnover, every point they score in
            # this possession counts, no time limit. Matches NBA.com's
            # "points off turnovers" definition. Flag cleared below when
            # this possession ends.
            if off_tov_poss[tid]:
                b_my_off["off_turnovers"]["count"] += 1
                b_my_off["off_turnovers"]["pts"] += sv
                b_opp_def["off_turnovers"]["count"] += 1
                b_opp_def["off_turnovers"]["pts"] += sv
            # Second chance (post-OREB continuation)
            if had_oreb_this_poss[tid]:
                b_my_off["second_chance"]["count"] += 1
                b_my_off["second_chance"]["pts"] += sv
                b_my_off["second_chance"]["fgm"] += 1
                b_my_off["second_chance"]["fga"] += 1
                b_opp_def["second_chance"]["count"] += 1
                b_opp_def["second_chance"]["pts"] += sv
                b_opp_def["second_chance"]["fgm"] += 1
                b_opp_def["second_chance"]["fga"] += 1
            # Fast break
            if possession_team == tid and possession_start_s is not None \
                    and (now_s - possession_start_s) <= FAST_BREAK_WINDOW_S:
                b_my_off["fast_break"]["count"] += 1
                b_my_off["fast_break"]["pts"] += sv
                b_my_off["fast_break"]["fgm"] += 1
                b_my_off["fast_break"]["fga"] += 1
                b_opp_def["fast_break"]["count"] += 1
                b_opp_def["fast_break"]["pts"] += sv
                b_opp_def["fast_break"]["fgm"] += 1
                b_opp_def["fast_break"]["fga"] += 1
            # Paint (coord-based classifier — NBA paint rectangle)
            if shot_in_paint(a):
                b_my_off["paint"]["count"] += 1
                b_my_off["paint"]["pts"] += sv
                b_my_off["paint"]["fgm"] += 1
                b_my_off["paint"]["fga"] += 1
                b_opp_def["paint"]["count"] += 1
                b_opp_def["paint"]["pts"] += sv
                b_opp_def["paint"]["fgm"] += 1
                b_opp_def["paint"]["fga"] += 1

            # And-one scaffolding: made shot sets the pending chain, cleared if
            # no shooting foul follows immediately.
            pending_andone = {"team": tid, "shot_value": sv, "shooter": a.get("personId")}

            # Possession ends on made FG (unless an OREB follows an FT, handled below).
            prev_missed_shot_team = None
            # Clear all pending flags for the scoring team.
            pending_livetov_until_s[tid] = None
            pending_anytov_until_s[tid]  = None
            off_tov_poss[tid] = False  # possession ended via made FG
            had_oreb_this_poss[tid] = False
            # New possession about to start for opponent (updated on next event).
            possession_team = opp_tid
            possession_start_s = now_s

        elif action_type == "Missed Shot":
            # For paint-FGA tracking on misses too (FG% denominator)
            if shot_in_paint(a):
                b_my_off["paint"]["fga"] += 1
                b_opp_def["paint"]["fga"] += 1
            # Within pending windows, the FGA still counts toward the chain's FG%.
            if pending_livetov_until_s[tid] is not None and now_s <= pending_livetov_until_s[tid]:
                b_my_off["transition_livetov"]["fga"] += 1
                b_opp_def["transition_livetov"]["fga"] += 1
            if had_oreb_this_poss[tid]:
                b_my_off["second_chance"]["fga"] += 1
                b_opp_def["second_chance"]["fga"] += 1
            if possession_team == tid and possession_start_s is not None \
                    and (now_s - possession_start_s) <= FAST_BREAK_WINDOW_S:
                b_my_off["fast_break"]["fga"] += 1
                b_opp_def["fast_break"]["fga"] += 1
            prev_missed_shot_team = tid
            pending_andone = None

        elif action_type == "Rebound":
            # Classify O vs D using prev_missed_shot_team.
            if prev_missed_shot_team == tid:
                had_oreb_this_poss[tid] = True
                # Possession continues for this team.
                possession_team = tid
                # Don't reset possession_start_s — fast-break window counts from original start.
            else:
                # Defensive rebound — possession switches, pending windows for this team cleared.
                possession_team = tid
                possession_start_s = now_s
                had_oreb_this_poss[tid] = False
                # The OTHER team's (opp of rebounder's) OREB streak ends.
                had_oreb_this_poss[opp_tid] = False
                # DREB doesn't inherit opp's off_tov_poss flag — new possession
                # starts from rebound, not from TO. Keep rebounder's existing
                # flag (they might've already been in a post-TO possession
                # that included a missed shot + their own DREB — but DREB
                # requires the OPP missed, which couldn't have happened in a
                # post-TO possession where my team has the ball, so this
                # branch means opp's possession ended via DREB → my flag
                # stays whatever it was).
                off_tov_poss[opp_tid] = False  # opp's possession ended
            prev_missed_shot_team = None

        elif action_type == "Turnover":
            # For the team that TURNED IT OVER, opponent gets a pending-score window.
            is_live = sub_type in LIVE_TOV_SUBTYPES
            deadline = now_s + LIVE_TOV_WINDOW_S
            if is_live:
                pending_livetov_until_s[opp_tid] = deadline
            pending_anytov_until_s[opp_tid] = deadline  # legacy, unused now for off_turnovers
            # Possession-based off-TO: the OPP team's new possession carries
            # the flag; the committing team's old possession is done so clear
            # their flag.
            off_tov_poss[opp_tid] = True
            off_tov_poss[tid] = False
            # TO always ends the possession for the committing team.
            had_oreb_this_poss[tid] = False
            had_oreb_this_poss[opp_tid] = False
            possession_team = opp_tid
            possession_start_s = now_s
            prev_missed_shot_team = None
            pending_andone = None

        elif action_type == "Foul":
            # Shooting foul right after a Made Shot by the same scoring team =
            # start of an and-one setup. We don't bump counters here; the
            # subsequent Made FT finalizes it.
            if sub_type != "Shooting":
                # Non-shooting foul doesn't affect our chains.
                pass
            # Dead-ball foul has no effect on pending windows — they expire
            # by time, not by whistle, for simplicity.

        elif action_type == "Free Throw":
            # Last FT of a sequence can be a made basket (counts toward and-one).
            # Pattern: "Free Throw 1 of 1" following a shooting foul right after
            # a Made Shot by the same team = and-one.
            made = "PTS)" in desc
            if made and pending_andone and pending_andone["team"] == tid:
                # Only count the "1 of 1" case — the bonus free throw from the shooting foul.
                m = re.search(r"Free Throw (\d+) of (\d+)", desc)
                if m and m.group(1) == "1" and m.group(2) == "1":
                    sv = pending_andone["shot_value"]
                    total_pts = sv + 1
                    b_my_off["and_ones"]["count"] += 1
                    b_my_off["and_ones"]["pts"] += total_pts
                    b_opp_def["and_ones"]["count"] += 1
                    b_opp_def["and_ones"]["pts"] += total_pts
                    pending_andone = None
            # Last FT of a sequence — count any made FTs toward off_tov if
            # this possession was post-TO, then clear the flag since the
            # possession ends on the last FT.
            if made:
                m = re.search(r"Free Throw (\d+) of (\d+)", desc)
                if m and m.group(1) == m.group(2):
                    if off_tov_poss[tid]:
                        b_my_off["off_turnovers"]["count"] += 1
                        b_my_off["off_turnovers"]["pts"] += 1
                        b_opp_def["off_turnovers"]["count"] += 1
                        b_opp_def["off_turnovers"]["pts"] += 1
                    off_tov_poss[tid] = False
            # Prev-missed-shot-team for rebound attribution on missed final FT
            if not made:
                m = re.search(r"Free Throw (\d+) of (\d+)", desc)
                if m and m.group(1) == m.group(2):
                    prev_missed_shot_team = tid

        last_clock_s = clock_s

    # Roll per-game local into season totals.
    for tid, bucket in local.items():
        b_season = teams.setdefault(tid, new_team_bucket())
        b_season["games"] += 1
        for side in ("offense", "defense"):
            for c in CHAIN_TYPES:
                for k in ("count", "pts", "poss", "fgm", "fga"):
                    b_season[side][c][k] += bucket[side][c][k]

    return True


def finalize(teams):
    """Compute PPP, FG%, and per-metric league ranks."""
    out = {}
    for tid, b in teams.items():
        if str(tid) not in NBA_TEAM_IDS:
            continue  # exhibition teams
        entry = {"games": b["games"], "offense": {}, "defense": {}}
        for side in ("offense", "defense"):
            for c in CHAIN_TYPES:
                raw = b[side][c]
                # PPP: only meaningful for types with a clear possession count.
                # We use count as the possession proxy for these — one scoring
                # "event" in the situation = roughly one possession where it happened.
                poss_proxy = raw["count"]
                ppp = (raw["pts"] / poss_proxy) if poss_proxy > 0 else None
                fg_pct = (raw["fgm"] / raw["fga"]) if raw["fga"] > 0 else None
                entry[side][c] = {
                    "count": raw["count"],
                    "pts": raw["pts"],
                    "per_game_pts": round(raw["pts"] / b["games"], 2) if b["games"] > 0 else None,
                    "per_game_count": round(raw["count"] / b["games"], 2) if b["games"] > 0 else None,
                    "fgm": raw["fgm"],
                    "fga": raw["fga"],
                    "ppp": round(ppp, 3) if ppp is not None else None,
                    "fg_pct": round(fg_pct, 3) if fg_pct is not None else None,
                    "pts_rank": None,
                    "fg_rank": None,
                }
        out[str(tid)] = entry

    # League ranks per (side, chain, metric). For OFFENSE, higher is better (you want
    # more points, higher FG%). For DEFENSE, lower is better (allow fewer points,
    # lower FG% allowed).
    for side in ("offense", "defense"):
        asc = side == "defense"
        for c in CHAIN_TYPES:
            for metric, rank_field in (("per_game_pts", "pts_rank"), ("fg_pct", "fg_rank")):
                entries = [(tid, t[side][c]) for tid, t in out.items() if t[side][c][metric] is not None]
                entries.sort(key=lambda kv: kv[1][metric] if asc else -kv[1][metric])
                for i, (tid, e) in enumerate(entries, 1):
                    e[rank_field] = i
    return out


def run():
    if not LEAGUE_SCHEDULE_PATH.exists():
        raise FileNotFoundError(f"{LEAGUE_SCHEDULE_PATH} missing")
    schedule = json.loads(LEAGUE_SCHEDULE_PATH.read_text())
    game_ids = [g["game_id"] for g in collect_played_games(schedule)]
    print(f"[team-sequences] {len(game_ids)} games to process")

    teams = {}
    processed = 0
    skipped = 0
    for i, gid in enumerate(game_ids, 1):
        if i % 100 == 0:
            print(f"[team-sequences] ({i}/{len(game_ids)})")
        if process_game(gid, teams):
            processed += 1
        else:
            skipped += 1

    finalized = finalize(teams)
    output = {
        "season": SEASON,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "games_processed": processed,
        "games_skipped": skipped,
        "chain_types": list(CHAIN_TYPES),
        "teams": finalized,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(output, indent=2))
    print(f"[team-sequences] wrote {OUT_PATH} — {len(finalized)} teams, processed={processed} skipped={skipped}")


if __name__ == "__main__":
    run()
