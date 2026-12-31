"""
Build per-player on/off opponent rim-attempt share from PBP (Session 12 ex#2).

For each player X:
  on_opp_fga    = opp FGA while X is on floor
  on_opp_rim_fga = opp rim FGA (shotDistance <= 4) while X is on floor
  off_opp_fga   = opp FGA in games X played, when X off floor
  off_opp_rim_fga = opp rim FGA in games X played, when X off floor

Then:
  on_rim_share  = on_opp_rim_fga  / on_opp_fga   (EB smoothed)
  off_rim_share = off_opp_rim_fga / off_opp_fga  (EB smoothed)
  on_off_rim_share_diff = off_rim_share - on_rim_share
    (positive = fewer rim attempts when X on floor = better rim deterrence)

Lineup attribution walks PBP like pipeline/build_stints.py:
  - Starters from boxscoretraditional
  - Substitutions update on_floor
  - Shot actions attributed to exact 10-player floor state at that moment

Usage:
  python3 -m scripts.build_on_off_rim_share --season 2026-27 --test-game 0022600114
  python3 -m scripts.build_on_off_rim_share --season 2026-27
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

from pipeline.pbp_events import (
    parse_sub, _norm, get_starters,
)

# ---- Multi-word last-name resolver (Session 12 ex#2 fix for Bug 1) ----
# pipeline.pbp_events.build_name_to_pid keys on `full_name.split()[-1]`, which
# breaks on "Tristan da Silva" (keys on "Silva" but PBP uses "da Silva") and
# on "Wendell Carter Jr." (keys on "Jr." but PBP uses "Carter Jr."). This
# local helper registers multiple last-name variants per player.

# Particles that commonly appear in the position before the surname core
_LC_PARTICLES = {"da", "de", "del", "della", "di", "du", "la", "le", "van", "von", "der", "den"}
# Suffixes that are typically appended to the surname
_SUFFIXES = {"jr.", "jr", "sr.", "sr", "ii", "iii", "iv", "v"}


def _last_name_variants(full_name: str) -> list[str]:
    """Return every plausible "last-name" string PBP might use for this player.

    Examples:
        "Dyson Daniels"           -> ["Daniels"]
        "Tristan da Silva"        -> ["Silva", "da Silva"]
        "Wendell Carter Jr."      -> ["Jr.", "Carter Jr."]
        "Nikola Vucevic"          -> ["Vucevic"]
    """
    parts = _norm(full_name).split()
    if not parts:
        return []
    variants = [parts[-1]]  # always include the raw last word
    if len(parts) >= 2:
        prev = parts[-2]
        # Case A: previous token is a lowercase particle → include "particle last"
        if prev.lower() in _LC_PARTICLES:
            variants.append(f"{prev} {parts[-1]}")
        # Case B: last token is a suffix → include "name suffix"
        if parts[-1].lower() in _SUFFIXES:
            variants.append(f"{prev} {parts[-1]}")
    return variants


def _build_name_to_pid_robust(roster: list) -> dict:
    """Like pipeline.pbp_events.build_name_to_pid but handles multi-word last names.

    Strategy:
      - For each player, generate all plausible PBP-style "last name" variants.
      - Register each variant pointing to the player's pid.
      - Also register "I. Lastname" forms using the first initial.
      - If two players share any variant, drop that ambiguous variant and keep
        only the initial+last form (same disambiguation as the upstream helper).
    """
    lookup: dict[str, int] = {}
    collisions: set[str] = set()

    for p in roster:
        pid = p["player_id"]
        pname = p["name"]
        initial = _norm(pname[0]) if pname else ""
        for variant in _last_name_variants(pname):
            # Bare variant
            if variant in lookup and lookup[variant] != pid:
                collisions.add(variant)
            else:
                lookup[variant] = pid
            # Initial + variant
            if initial:
                i_variant = f"{initial}. {variant}"
                if i_variant in lookup and lookup[i_variant] != pid:
                    collisions.add(i_variant)
                else:
                    lookup[i_variant] = pid

    # Remove ambiguous bare variants (keep initial+variant forms only)
    for v in collisions:
        if v in lookup and "." not in v[:3]:
            lookup.pop(v, None)
    return lookup
from pipeline import league_box_cache

APP_PUBLIC = Path("app/public")
RAW_PBP    = Path("data/raw/league_pbp")

_SUBSTITUTION = "Substitution"
_MADE_SHOT    = "Made Shot"
_MISSED_SHOT  = "Missed Shot"

RIM_DIST_THRESHOLD = 4  # NBA convention: rim = ≤4ft


def _load_pbp(game_id: str, season: str) -> dict:
    return json.loads((RAW_PBP / season / f"{game_id}.json").read_text())


def _is_rim(shot_distance) -> bool:
    try:
        return int(shot_distance or 0) <= RIM_DIST_THRESHOLD
    except (TypeError, ValueError):
        return False


def walk_game(game_id: str, season: str, rosters: dict, verbose: bool = False):
    """Walk one game's PBP, attribute every FGA to the on-court defender lineup.

    Returns {player_id: {
      "on_opp_fga": int, "on_opp_rim_fga": int,
      "team_opp_fga_this_game": int, "team_opp_rim_fga_this_game": int,
      "team_id": int,
    }} for every player who appeared in the game.
    """
    try:
        pbp = _load_pbp(game_id, season)
        box = league_box_cache.load(game_id)
    except Exception as e:
        if verbose: print(f"  SKIP {game_id}: {e}")
        return None

    try:
        on_floor = {int(tid): set(pids) for tid, pids in get_starters(box).items()}
    except Exception as e:
        if verbose: print(f"  SKIP {game_id} (starters): {e}")
        return None
    if len(on_floor) != 2:
        if verbose: print(f"  SKIP {game_id}: expected 2 teams, got {len(on_floor)}")
        return None

    team_ids = sorted(on_floor.keys())
    # Players who appear at all in this game (starters + anyone subbed in)
    players_in_game = {tid: set(on_floor[tid]) for tid in team_ids}

    # Per-team name → pid lookups for sub resolution
    name_lookups = {}
    for tid in team_ids:
        team = rosters.get("teams", {}).get(str(tid))
        if team:
            name_lookups[tid] = _build_name_to_pid_robust(team["players"])

    actions = pbp.get("game", {}).get("actions", [])
    if not actions:
        return None

    # Per-player on-court shot counts
    per_player_on = defaultdict(lambda: {"on_opp_fga": 0, "on_opp_rim_fga": 0})
    # Per-team game totals (for off computation downstream)
    team_opp_fga     = {tid: 0 for tid in team_ids}
    team_opp_rim_fga = {tid: 0 for tid in team_ids}
    # Diagnostic counters
    skipped_wrong_tid = 0
    attributed_shots  = 0

    for a in actions:
        atype = a.get("actionType", "")
        tid = a.get("teamId", 0) or 0

        # ── Substitution: update on_floor for the subbing team ──
        if atype == _SUBSTITUTION:
            incoming_name, _ = parse_sub(a.get("description", "") or "")
            outgoing_pid = a.get("personId", 0) or 0
            lookup = name_lookups.get(tid, {})
            incoming_pid = lookup.get(_norm(incoming_name)) if incoming_name else None
            team_floor = on_floor.setdefault(tid, set())
            if outgoing_pid in team_floor:
                team_floor.discard(outgoing_pid)
            if incoming_pid:
                team_floor.add(incoming_pid)
                players_in_game[tid].add(incoming_pid)
            continue

        # ── Field goal attempt (made or missed) ──
        if atype in (_MADE_SHOT, _MISSED_SHOT) and a.get("isFieldGoal") and tid in team_ids:
            shooter_tid = tid
            defender_tid = [t for t in team_ids if t != shooter_tid][0]
            is_rim = _is_rim(a.get("shotDistance"))

            team_opp_fga[defender_tid] += 1
            if is_rim:
                team_opp_rim_fga[defender_tid] += 1

            # Attribute to each defender currently on floor
            defenders_on_floor = on_floor.get(defender_tid, set())
            for pid in defenders_on_floor:
                per_player_on[pid]["on_opp_fga"] += 1
                if is_rim:
                    per_player_on[pid]["on_opp_rim_fga"] += 1
            attributed_shots += 1

    # Build result dict
    result = {}
    for tid in team_ids:
        for pid in players_in_game[tid]:
            pp = per_player_on.get(pid, {"on_opp_fga": 0, "on_opp_rim_fga": 0})
            result[pid] = {
                "on_opp_fga":              pp["on_opp_fga"],
                "on_opp_rim_fga":          pp["on_opp_rim_fga"],
                "team_opp_fga_this_game":  team_opp_fga[tid],
                "team_opp_rim_fga_this_game": team_opp_rim_fga[tid],
                "team_id":                 tid,
            }

    if verbose:
        tot_fga = sum(team_opp_fga.values())
        tot_rim = sum(team_opp_rim_fga.values())
        print(f"  {game_id}: attributed {attributed_shots} FGA "
              f"(team totals: {tot_fga} FGA, {tot_rim} rim)")

    return result


def test_single_game(season: str, game_id: str):
    """Phase 1 sanity check: walk one game and show per-player attribution."""
    rosters = json.loads((APP_PUBLIC / f"team_rosters-{season}.json").read_text())
    result = walk_game(game_id, season, rosters, verbose=True)
    if result is None:
        print(f"Game {game_id} failed to walk. Aborting test.")
        return

    # Group by team, show opp FGA contributed per player (sanity: per-team should sum to team_opp_fga * 5 roughly, since 5 defenders are on floor each shot)
    by_team = defaultdict(list)
    for pid, d in result.items():
        by_team[d["team_id"]].append((pid, d))

    for tid in sorted(by_team):
        print(f"\n  TEAM {tid} (defender perspective):")
        # Load player names from rosters
        team = rosters.get("teams", {}).get(str(tid), {})
        pid_to_name = {p["player_id"]: p["name"] for p in team.get("players", [])}
        rows = sorted(by_team[tid], key=lambda x: -x[1]["on_opp_fga"])
        for pid, d in rows:
            name = pid_to_name.get(pid, f"pid_{pid}")
            team_opp = d["team_opp_fga_this_game"]
            on_share = d["on_opp_fga"] / team_opp if team_opp else 0
            off_fga = team_opp - d["on_opp_fga"]
            on_rim_rate = d["on_opp_rim_fga"] / d["on_opp_fga"] if d["on_opp_fga"] else 0
            off_rim_rate = (d["team_opp_rim_fga_this_game"] - d["on_opp_rim_fga"]) / off_fga if off_fga else 0
            print(f"    {name:30s}  on_opp_fga={d['on_opp_fga']:3d} rim={d['on_opp_rim_fga']:2d} ({on_rim_rate*100:5.1f}%) "
                  f"| off_opp_fga={off_fga:3d} off_rim%={off_rim_rate*100:5.1f}%")
        # Sanity: sum of on_opp_fga across starters at opening tipoff should equal 5 * (attempts during that stint).
        # Across the full game, sum of on_opp_fga across ALL defenders = 5 * team_opp_fga (each shot is defended by 5 players simultaneously)
        total_on = sum(d["on_opp_fga"] for _, d in by_team[tid])
        expected = 5 * by_team[tid][0][1]["team_opp_fga_this_game"]
        print(f"    SANITY: sum(on_opp_fga across defenders) = {total_on}  (should == 5×opp_fga = {expected})"
              f"  {'✓' if total_on == expected else '✗ MISMATCH — subs not being tracked correctly'}")


def _played_game_ids_from_schedule(season: str) -> list[str]:
    """Return list of played REGULAR-SEASON game_ids. Game IDs starting '002'
    are regular season; '001' is preseason; '004' is playoffs."""
    sched = json.loads((APP_PUBLIC / f"league_schedule-{season}.json").read_text())
    seen = set()
    for tid_s, tinfo in sched.get("schedules_by_team", {}).items():
        for game in tinfo.get("games", []):
            gid = game.get("game_id", "")
            if not gid or not gid.startswith("002"):
                continue
            # Played = has Final status or nonzero recorded score
            if game.get("status") == "Final" or (game.get("team_score") and game.get("opp_score")):
                seen.add(gid)
    return sorted(seen)


def aggregate_season(season: str) -> dict:
    """Aggregate per-player on/off opp rim-share across all played games."""
    rosters = json.loads((APP_PUBLIC / f"team_rosters-{season}.json").read_text())
    game_ids = _played_game_ids_from_schedule(season)
    print(f"[rim-share] {season}: {len(game_ids)} played games to process")

    # Per-player accumulators
    agg = defaultdict(lambda: {
        "on_opp_fga": 0, "on_opp_rim_fga": 0,
        "team_opp_fga_total": 0, "team_opp_rim_fga_total": 0,
        "games_played": 0, "team_ids": set(),
    })

    # Walk games
    skipped = 0
    for i, gid in enumerate(game_ids):
        if (i + 1) % 100 == 0:
            print(f"  {i+1}/{len(game_ids)} games processed")
        result = walk_game(gid, season, rosters)
        if result is None:
            skipped += 1
            continue
        for pid, d in result.items():
            a = agg[pid]
            a["on_opp_fga"]            += d["on_opp_fga"]
            a["on_opp_rim_fga"]        += d["on_opp_rim_fga"]
            a["team_opp_fga_total"]    += d["team_opp_fga_this_game"]
            a["team_opp_rim_fga_total"] += d["team_opp_rim_fga_this_game"]
            a["games_played"]          += 1
            a["team_ids"].add(d["team_id"])

    print(f"[rim-share] aggregated {len(agg)} players; skipped {skipped} games")
    return dict(agg)


def compute_rim_share_diff(agg: dict, prior_fga: float = 100.0, prior_rim_rate: float = 0.35) -> dict:
    """Compute EB-smoothed on/off opp rim share and diff per player.

    EB smoothing: shrink the rim rate toward league-prior with k=prior_fga
    pseudo-attempts (prevents noise from low-sample players).

    Returns {player_id: {
        "on_opp_fga": int, "on_opp_rim_fga": int,
        "off_opp_fga": int, "off_opp_rim_fga": int,
        "on_rim_share": float, "off_rim_share": float,
        "on_off_rim_share_diff": float,
        "games_played": int, "team_id": int,
    }}
    """
    out = {}
    for pid, a in agg.items():
        on_fga = a["on_opp_fga"]
        on_rim = a["on_opp_rim_fga"]
        off_fga = a["team_opp_fga_total"] - on_fga
        off_rim = a["team_opp_rim_fga_total"] - on_rim
        # EB smoothing
        on_rim_share  = (on_rim  + prior_rim_rate * prior_fga) / (on_fga  + prior_fga)
        off_rim_share = (off_rim + prior_rim_rate * prior_fga) / (off_fga + prior_fga)
        # Positive = fewer rim attempts when X is on floor
        diff = off_rim_share - on_rim_share
        out[pid] = {
            "on_opp_fga":  int(on_fga),
            "on_opp_rim_fga": int(on_rim),
            "off_opp_fga": int(off_fga),
            "off_opp_rim_fga": int(off_rim),
            "on_rim_share":  round(on_rim_share, 4),
            "off_rim_share": round(off_rim_share, 4),
            "on_off_rim_share_diff": round(diff, 4),
            "games_played": a["games_played"],
            "team_id": next(iter(a["team_ids"])) if a["team_ids"] else None,
        }
    return out


def reality_check(diffs: dict, season: str, min_on_fga: int = 500):
    """Print top-15 and bottom-15 on_off_rim_share_diff for players with >= min_on_fga."""
    rosters = json.loads((APP_PUBLIC / f"team_rosters-{season}.json").read_text())
    pid_to_name = {}
    for tid_s, tinfo in rosters["teams"].items():
        for p in tinfo["players"]:
            pid_to_name[p["player_id"]] = p["name"]

    rows = [(pid, d) for pid, d in diffs.items() if d["on_opp_fga"] >= min_on_fga]
    rows.sort(key=lambda x: -x[1]["on_off_rim_share_diff"])

    print(f"\n[rim-share] REALITY CHECK: top-15 best rim deterrents (min {min_on_fga} on_opp_fga)")
    header = "%-30s %8s %6s %6s %8s %8s %4s" % ("Player", "diff", "on%", "off%", "on_fga", "off_fga", "GP")
    print(header)
    for pid, d in rows[:15]:
        name = pid_to_name.get(pid, f"pid_{pid}")
        print(f"{name:<30} {d['on_off_rim_share_diff']:+8.4f} {d['on_rim_share']*100:5.1f}% {d['off_rim_share']*100:5.1f}% "
              f"{d['on_opp_fga']:8d} {d['off_opp_fga']:8d} {d['games_played']:4d}")

    print(f"\n[rim-share] bottom-15 worst (players opponents attack the rim MORE against)")
    for pid, d in rows[-15:]:
        name = pid_to_name.get(pid, f"pid_{pid}")
        print(f"{name:<30} {d['on_off_rim_share_diff']:+8.4f} {d['on_rim_share']*100:5.1f}% {d['off_rim_share']*100:5.1f}% "
              f"{d['on_opp_fga']:8d} {d['off_opp_fga']:8d} {d['games_played']:4d}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", required=True)
    ap.add_argument("--test-game", help="Run single-game sanity test")
    ap.add_argument("--aggregate", action="store_true", help="Full-season aggregation + reality-check")
    ap.add_argument("--min-on-fga", type=int, default=500, help="Min on_opp_fga for reality-check inclusion")
    args = ap.parse_args()

    if args.test_game:
        test_single_game(args.season, args.test_game)
    elif args.aggregate:
        agg = aggregate_season(args.season)
        diffs = compute_rim_share_diff(agg)
        # Write to disk
        out_path = APP_PUBLIC / f"on_off_rim_share-{args.season}.json"
        out_path.write_text(json.dumps({str(pid): d for pid, d in diffs.items()}, indent=2, default=str))
        print(f"[rim-share] wrote {out_path} ({len(diffs)} players)")
        reality_check(diffs, args.season, args.min_on_fga)
    else:
        print("Specify --test-game GID or --aggregate")
