"""
Compute per-player clutch stats from play-by-play v3.

Clutch = period >= 4 AND clock_s_remaining <= 300 AND |margin_before_event| <= 5
(NBA.com's standard definition — last 5:00 of Q4 or OT, within 5 points).

Phase 2 ship 1 of claude/pbp-pipeline-plan.md. First user-visible analytic
on top of the Phase 1 PBP fetcher. Pipeline-only here — frontend placement
is a separate conversation (per Kevin's Dec 24 decision).

Reads:
  app/public/league_schedule-<SEASON>.json         - find Final games
  app/public/team_rosters-<SEASON>.json            - resolve incoming-sub names
  PBP from R2 via league_pbp_cache.load(game_id)
  Boxscore (traditional) via league_box_cache.load(game_id) - starting lineups

Writes:
  app/public/per_player_clutch-<SEASON>.json

Output shape:
  {
    "season": "...",
    "generated_at": "...",
    "games_processed": N,
    "definition": "NBA standard: last 5:00 of Q4/OT, |margin| <= 5",
    "players": {
      "<player_id>": {
        "name": "...",
        "team_id": "<primary_team_id>",     # last team seen for this player
        "clutch_games": N,                   # games where this player
                                             # was on floor during >=1 clutch event
        "clutch_min": 123.4,                 # approximation, see MIN note below
        "pts": X, "fgm": X, "fga": X, "fg3m": X, "fg3a": X,
        "ftm": X, "fta": X, "reb": X, "ast": X, "stl": X, "blk": X, "tov": X,
        "plus_minus": X,                    # team points scored minus allowed
                                            # while this player was on floor in clutch
        "fg_pct": X, "fg3_pct": X, "ft_pct": X,
        "efg_pct": X, "ts_pct": X
      },
      ...
    }
  }

MIN approximation note:
  Clutch MIN is computed by walking PBP chronologically and summing the
  time between consecutive events for each player who was on the floor
  during a clutch stretch (period >= 4, clock <= 5:00, margin <= 5).
  Edge effects undercount by a few seconds per clutch stretch (the
  "preceding" time before the first clutch event, and "following" time
  after the last clutch event of a stretch). Precise MIN comes later,
  when Phase 2 ship 2+ builds the full 5-man lineup state reconstruction.
"""
import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from pipeline import league_box_cache, league_pbp_cache
from pipeline.config import SEASON

LEAGUE_SCHEDULE_PATH = Path(f"app/public/league_schedule-{SEASON}.json")
ROSTERS_PATH = Path(f"app/public/team_rosters-{SEASON}.json")
OUT_PATH = Path(f"app/public/per_player_clutch-{SEASON}.json")

# The 30 real NBA team IDs. Keys in the schedule's schedules_by_team dict
# are strings. Exhibition/preseason buckets (e.g. London) are excluded.
NBA_TEAM_IDS = frozenset(str(tid) for tid in range(1610612737, 1610612767))

# Clutch thresholds (NBA standard definition)
CLUTCH_PERIOD_MIN = 4       # Q4 or any OT
CLUTCH_CLOCK_S_MAX = 300    # last 5:00
CLUTCH_MARGIN_MAX = 5       # within 5 points

# Parse "PT07M10.00S" -> 430.0 seconds remaining in the period
_CLOCK_RE = re.compile(r"PT(\d+)M([\d.]+)S")


def parse_clock(clock: str) -> float:
    """ISO 8601 duration like PT07M10.00S -> 430.0 seconds remaining."""
    m = _CLOCK_RE.match(clock)
    if not m:
        return 0.0
    return int(m.group(1)) * 60 + float(m.group(2))


# Parse "SUB: Landale FOR Daniels" -> ("Landale", "Daniels")
_SUB_RE = re.compile(r"SUB:\s*(.+?)\s+FOR\s+(.+?)\s*$")


def parse_sub(description: str):
    """Returns (incoming_name, outgoing_name) or (None, None)."""
    m = _SUB_RE.match(description.strip())
    if not m:
        return None, None
    return m.group(1).strip(), m.group(2).strip()


def _norm(name: str) -> str:
    """ASCII-normalize a player name. Dončić -> Doncic, Pöltl -> Poltl.
    PBP descriptions sometimes strip diacritics; our roster keeps them.
    Normalizing both sides lets the lookup match."""
    if not name:
        return ""
    return unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")


def build_name_to_pid(roster: list) -> dict:
    """
    Build a lookup from PBP-style name (last name, or "I. Lastname" for
    ambiguous cases) to player_id. PBP uses just the last name when
    unambiguous within the team's roster; otherwise initial + last.
    We handle both forms by indexing both.

    Returns: {"Daniels": 1630700, "D. Daniels": 1630700, ...}
    """
    # Group by last name to detect duplicates. Normalize both the last
    # name (for grouping) AND the initial (so e.g. an accented first letter
    # like Á lines up with PBP's ASCII "A.").
    by_last = {}
    for p in roster:
        last = _norm(p["name"].split()[-1])
        by_last.setdefault(last, []).append(p)

    lookup = {}
    for last, players in by_last.items():
        if len(players) == 1:
            p = players[0]
            # Index by last name alone (unambiguous)
            lookup[last] = p["player_id"]
            # Also index by initial + last (PBP sometimes uses this anyway)
            initial = _norm(p["name"][0])
            lookup[f"{initial}. {last}"] = p["player_id"]
        else:
            # Ambiguous: only resolve via initial + last
            for p in players:
                initial = _norm(p["name"][0])
                lookup[f"{initial}. {last}"] = p["player_id"]
    return lookup


def get_starters(boxscore: dict) -> dict:
    """Returns {team_id: set(player_ids)} for the Q1 starting 5 of each team."""
    ps = next(
        (r for r in boxscore["resultSets"] if r["name"] == "PlayerStats"),
        None,
    )
    if not ps:
        raise ValueError("boxscore missing PlayerStats")
    h = ps["headers"]
    sp_idx = h.index("START_POSITION")
    pid_idx = h.index("PLAYER_ID")
    tid_idx = h.index("TEAM_ID")

    starters = {}
    for row in ps["rowSet"]:
        if row[sp_idx]:  # non-empty position = starter
            starters.setdefault(row[tid_idx], set()).add(row[pid_idx])
    return starters


def process_game(game_id: str, rosters: dict, per_player: dict):
    """Walk one game's PBP, accumulate clutch stats into per_player dict in place."""
    try:
        pbp = league_pbp_cache.load(game_id)
        box = league_box_cache.load(game_id)  # traditional, no suffix
    except Exception as e:
        print(f"[clutch] {game_id} SKIPPED: {e}")
        return False

    actions = pbp.get("game", {}).get("actions", [])
    if not actions:
        print(f"[clutch] {game_id} SKIPPED: empty actions")
        return False

    # Starting lineups (Q1)
    on_floor = {int(tid): set(pids) for tid, pids in get_starters(box).items()}

    # Per-team name->pid lookup for substitution resolution
    name_lookups = {}
    for tid in on_floor.keys():
        team = rosters["teams"].get(str(tid))
        if team:
            name_lookups[tid] = build_name_to_pid(team["players"])

    # Running score before each event; event.scoreHome/scoreAway is AFTER
    prev_home, prev_away = 0, 0

    # Track per-player clutch-time in this game. Map pid -> seconds in clutch.
    clutch_time_s = {}
    # Track whether a player touched the floor during any clutch event in this game.
    clutch_game_players = set()

    in_clutch = False
    last_clutch_tick_period = None
    last_clutch_tick_clock_s = None

    def elapsed_seconds(period, clock_s):
        """Game-time elapsed from tipoff. Regulation quarters are 720s.
        OT periods are 300s. period 1 = Q1 (0..720)."""
        if period <= 4:
            return (period - 1) * 720 + (720 - clock_s)
        else:
            # OT periods start at 4*720 = 2880 (end of regulation)
            # OT1 goes 2880..3180, OT2 3180..3480, etc.
            return 2880 + (period - 5) * 300 + (300 - clock_s)

    def add_clutch_time(period, clock_s):
        """Accumulate clutch-time for everyone on floor from the last
        clutch tick to (period, clock_s). No-op if there's no prior tick
        or we've crossed a period boundary (which would make the elapsed
        math wrong)."""
        nonlocal last_clutch_tick_period, last_clutch_tick_clock_s
        if last_clutch_tick_period is None:
            return
        # Only accumulate within the same period to keep the math simple.
        # Period boundaries flush the tick.
        if period != last_clutch_tick_period:
            return
        # clock decreases within a period, so last_tick_clock_s >= current clock_s
        delta = last_clutch_tick_clock_s - clock_s
        if delta <= 0:
            return
        for team_ids in on_floor.values():
            for pid in team_ids:
                clutch_time_s[pid] = clutch_time_s.get(pid, 0) + delta
                clutch_game_players.add(pid)

    for a in actions:
        period = a.get("period", 0)
        clock_s = parse_clock(a.get("clock", "PT00M00.00S"))
        action_type = a.get("actionType", "")
        sub_type = a.get("subType", "")
        pid = a.get("personId", 0) or 0
        tid = a.get("teamId", 0) or 0
        desc = a.get("description", "") or ""

        # ---- update in_clutch state based on margin BEFORE this event ----
        margin_before = abs(prev_home - prev_away)
        was_in_clutch = in_clutch
        in_clutch = (
            period >= CLUTCH_PERIOD_MIN
            and clock_s <= CLUTCH_CLOCK_S_MAX
            and margin_before <= CLUTCH_MARGIN_MAX
        )

        # Accumulate clutch time between the last tick and now (if we were
        # in clutch over that interval).
        if was_in_clutch:
            add_clutch_time(period, clock_s)

        # Update the tick
        if in_clutch:
            last_clutch_tick_period = period
            last_clutch_tick_clock_s = clock_s
        else:
            last_clutch_tick_period = None
            last_clutch_tick_clock_s = None

        # ---- handle substitutions (always, regardless of clutch) ----
        if action_type == "Substitution":
            incoming_name, outgoing_name = parse_sub(desc)
            outgoing_pid = pid  # PBP tags the outgoing player's personId
            lookup = name_lookups.get(tid, {})
            incoming_pid = lookup.get(_norm(incoming_name)) if incoming_name else None
            team_floor = on_floor.setdefault(tid, set())
            if outgoing_pid in team_floor:
                team_floor.discard(outgoing_pid)
            if incoming_pid:
                team_floor.add(incoming_pid)
            # (If we couldn't resolve the incoming player, we lose track of
            # one slot for the rest of the game. Rare — happens only when
            # the roster file is stale relative to the PBP.)

        # ---- attribute clutch stat events ----
        if in_clutch and pid > 0:
            p = per_player.setdefault(pid, {
                "name": a.get("playerName", "") or "",
                "team_id": tid,
                "pts": 0, "fgm": 0, "fga": 0,
                "fg3m": 0, "fg3a": 0,
                "ftm": 0, "fta": 0,
                "reb": 0, "ast": 0,
                "stl": 0, "blk": 0, "tov": 0,
                "plus_minus_floor": {},   # per-game +/- accumulator; later rolled up
                "_clutch_games": set(),
            })
            # Always update name (handles mid-season team changes keeping the latest)
            p["name"] = a.get("playerName", "") or p["name"]
            p["team_id"] = tid or p["team_id"]

            # Shots
            if action_type == "Made Shot":
                shot_value = a.get("shotValue", 0) or 0
                p["pts"] += shot_value
                p["fga"] += 1
                p["fgm"] += 1
                if shot_value == 3:
                    p["fg3a"] += 1
                    p["fg3m"] += 1
            elif action_type == "Missed Shot":
                shot_value = a.get("shotValue", 0) or 0
                p["fga"] += 1
                if shot_value == 3:
                    p["fg3a"] += 1
            elif action_type == "Free Throw":
                p["fta"] += 1
                # "Free Throw 1 of 2 (1 PTS)" vs "Free Throw 1 of 2" (miss)
                # Made FTs have "(X PTS)" in description
                if "PTS)" in desc:
                    p["ftm"] += 1
                    p["pts"] += 1
            elif action_type == "Rebound":
                p["reb"] += 1
            elif action_type == "Turnover":
                p["tov"] += 1
            elif action_type == "":
                # Steals + blocks are under empty actionType (NBA.com quirk).
                # Description disambiguates.
                if " STEAL " in desc or desc.endswith("STEAL"):
                    p["stl"] += 1
                elif " BLOCK " in desc or desc.endswith("BLOCK") or "BLOCK (" in desc:
                    p["blk"] += 1

        # Assists are on Made Shot events — assister id isn't a separate event.
        # PBP description format: "... (<Last> X AST)". Also has personId of
        # the shooter, not the assister. Resolve assister from description +
        # roster lookup.
        if in_clutch and action_type == "Made Shot":
            # Look for " (<AssisterName> X AST)" pattern
            ast_m = re.search(r"\(([^()]+?)\s+\d+\s+AST\)", desc)
            if ast_m:
                ast_name = ast_m.group(1).strip()
                lookup = name_lookups.get(tid, {})
                ast_pid = lookup.get(_norm(ast_name))
                if ast_pid:
                    ap = per_player.setdefault(ast_pid, {
                        "name": ast_name, "team_id": tid,
                        "pts": 0, "fgm": 0, "fga": 0,
                        "fg3m": 0, "fg3a": 0,
                        "ftm": 0, "fta": 0,
                        "reb": 0, "ast": 0,
                        "stl": 0, "blk": 0, "tov": 0,
                        "plus_minus_floor": {},
                        "_clutch_games": set(),
                    })
                    ap["ast"] += 1
                    ap["_clutch_games"].add(game_id)

        # ---- plus/minus: for scoring events in clutch, +/- goes to all
        #      on-floor players of the scoring team (positive) and the
        #      opposing team (negative). ----
        if in_clutch and (action_type == "Made Shot" or (action_type == "Free Throw" and "PTS)" in desc)):
            shot_value = a.get("shotValue", 0) or 0
            if action_type == "Free Throw":
                shot_value = 1
            if shot_value > 0 and tid > 0:
                for team_id, team_floor in on_floor.items():
                    sign = 1 if team_id == tid else -1
                    for fpid in team_floor:
                        fp = per_player.setdefault(fpid, {
                            "name": "", "team_id": team_id,
                            "pts": 0, "fgm": 0, "fga": 0,
                            "fg3m": 0, "fg3a": 0,
                            "ftm": 0, "fta": 0,
                            "reb": 0, "ast": 0,
                            "stl": 0, "blk": 0, "tov": 0,
                            "plus_minus_floor": {},
                            "_clutch_games": set(),
                        })
                        fp["plus_minus_floor"][game_id] = (
                            fp["plus_minus_floor"].get(game_id, 0) + sign * shot_value
                        )
                        fp["_clutch_games"].add(game_id)

        # Track clutch games for any player with an attributed stat
        if in_clutch and pid > 0 and pid in per_player:
            per_player[pid]["_clutch_games"].add(game_id)

        # ---- update running score AFTER processing this event ----
        try:
            prev_home = int(a.get("scoreHome") or prev_home)
            prev_away = int(a.get("scoreAway") or prev_away)
        except (ValueError, TypeError):
            pass

    # ---- roll up this game's MIN into per_player ----
    for pid, seconds in clutch_time_s.items():
        p = per_player.setdefault(pid, {
            "name": "", "team_id": 0,
            "pts": 0, "fgm": 0, "fga": 0,
            "fg3m": 0, "fg3a": 0,
            "ftm": 0, "fta": 0,
            "reb": 0, "ast": 0,
            "stl": 0, "blk": 0, "tov": 0,
            "plus_minus_floor": {},
            "_clutch_games": set(),
        })
        p.setdefault("_clutch_min_seconds", 0)
        p["_clutch_min_seconds"] += seconds
        if pid in clutch_game_players:
            p["_clutch_games"].add(game_id)

    return True


def finalize(per_player: dict) -> dict:
    """Roll up internal accumulators into the final output shape."""
    out = {}
    for pid, p in per_player.items():
        min_s = p.get("_clutch_min_seconds", 0)
        pm_total = sum(p.get("plus_minus_floor", {}).values())
        fgm, fga = p["fgm"], p["fga"]
        fg3m, fg3a = p["fg3m"], p["fg3a"]
        ftm, fta = p["ftm"], p["fta"]
        pts = p["pts"]

        fg_pct = fgm / fga if fga > 0 else None
        fg3_pct = fg3m / fg3a if fg3a > 0 else None
        ft_pct = ftm / fta if fta > 0 else None
        efg_pct = (fgm + 0.5 * fg3m) / fga if fga > 0 else None
        # TS% denominator uses 0.44 * FTA as the "FT trips" estimator
        tsa = fga + 0.44 * fta
        ts_pct = pts / (2 * tsa) if tsa > 0 else None

        out[str(pid)] = {
            "name": p["name"],
            "team_id": p["team_id"],
            "clutch_games": len(p.get("_clutch_games", set())),
            "clutch_min": round(min_s / 60.0, 1),
            "pts": pts,
            "fgm": fgm, "fga": fga,
            "fg3m": fg3m, "fg3a": fg3a,
            "ftm": ftm, "fta": fta,
            "reb": p["reb"],
            "ast": p["ast"],
            "stl": p["stl"],
            "blk": p["blk"],
            "tov": p["tov"],
            "plus_minus": pm_total,
            "fg_pct": round(fg_pct, 3) if fg_pct is not None else None,
            "fg3_pct": round(fg3_pct, 3) if fg3_pct is not None else None,
            "ft_pct": round(ft_pct, 3) if ft_pct is not None else None,
            "efg_pct": round(efg_pct, 3) if efg_pct is not None else None,
            "ts_pct": round(ts_pct, 3) if ts_pct is not None else None,
        }
    return out


def collect_played_games(schedule: dict) -> list[str]:
    """Same pattern as fetch_league_pbp/fetch_league_boxscores — dedupe
    by game_id across team buckets, keep only Final games from the 30
    real NBA team buckets."""
    seen = set()
    out = []
    for tid, team_info in schedule.get("schedules_by_team", {}).items():
        if tid not in NBA_TEAM_IDS:
            continue
        for g in team_info.get("games", []):
            gid = g.get("game_id")
            if gid and gid not in seen and g.get("status_code") == 3:
                seen.add(gid)
                out.append(gid)
    return out


def run():
    if not LEAGUE_SCHEDULE_PATH.exists():
        raise FileNotFoundError(
            f"{LEAGUE_SCHEDULE_PATH} missing — league schedule fetch must run first."
        )
    if not ROSTERS_PATH.exists():
        raise FileNotFoundError(
            f"{ROSTERS_PATH} missing — team roster fetch must run first."
        )

    schedule = json.loads(LEAGUE_SCHEDULE_PATH.read_text())
    rosters = json.loads(ROSTERS_PATH.read_text())
    game_ids = collect_played_games(schedule)
    print(f"[clutch] {len(game_ids)} games to process")

    per_player = {}
    processed = 0
    skipped = 0
    for i, gid in enumerate(game_ids, 1):
        if i % 50 == 0:
            print(f"[clutch] ({i}/{len(game_ids)})")
        if process_game(gid, rosters, per_player):
            processed += 1
        else:
            skipped += 1

    final = finalize(per_player)
    output = {
        "season": SEASON,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "games_processed": processed,
        "games_skipped": skipped,
        "definition": "NBA standard: last 5:00 of Q4/OT, |margin| <= 5",
        "players": final,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(output, indent=2))
    print(f"[clutch] wrote {OUT_PATH} — {len(final)} players, "
          f"processed={processed} skipped={skipped}")


if __name__ == "__main__":
    run()
