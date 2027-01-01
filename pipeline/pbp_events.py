"""
Shared PBP event-parsing helpers.

Extracted from transform_pbp_clutch.py (Ship 1) during Ship 2 to serve
both the clutch transform and the new lineup transform. Any future PBP
transform (per-quarter splits, event sequences, etc.) should also
import from here instead of duplicating these utilities.

Covers:
  - Clock parsing (ISO 8601 duration -> seconds)
  - Substitution description parsing
  - ASCII name normalization (Dončić -> Doncic etc.)
  - Roster lookup build
  - Starting lineup extraction from boxscore
  - Game-time elapsed calculation
  - Steal/block detection (from the blank-actionType pattern)
  - Schedule filtering (collect played games from a 30-team schedule)
  - Clutch window constants + helper

See claude/pbp-pipeline-plan.md for the overall PBP arc this supports.
"""
from __future__ import annotations

import json
import re
import unicodedata


# ---- Constants ----

# The 30 real NBA team IDs (standard NBA.com encoding). Keys in the
# league schedule's schedules_by_team dict are strings. Exhibition /
# preseason buckets (e.g. London Lions, team_id 50015) are excluded.
NBA_TEAM_IDS = frozenset(str(tid) for tid in range(1610612737, 1610612767))

# Clutch window thresholds (NBA standard definition)
CLUTCH_PERIOD_MIN = 4       # Q4 or any OT
CLUTCH_CLOCK_S_MAX = 300    # last 5:00
CLUTCH_MARGIN_MAX = 5       # within 5 points

# Regulation periods are 12:00 (720s); OT periods are 5:00 (300s)
REG_PERIOD_SECONDS = 720
OT_PERIOD_SECONDS = 300


# ---- Clock parsing ----

_CLOCK_RE = re.compile(r"PT(\d+)M([\d.]+)S")


def parse_clock(clock: str) -> float:
    """ISO 8601 duration like PT07M10.00S -> 430.0 seconds remaining
    in the period."""
    m = _CLOCK_RE.match(clock or "")
    if not m:
        return 0.0
    return int(m.group(1)) * 60 + float(m.group(2))


def elapsed_seconds(period: int, clock_s: float) -> float:
    """Game-time elapsed from tipoff, in seconds. Regulation quarters
    are 720s each; OT periods are 300s each. period=1 is Q1."""
    if period <= 4:
        return (period - 1) * REG_PERIOD_SECONDS + (REG_PERIOD_SECONDS - clock_s)
    # OT periods start at 4 * 720 = 2880 (end of regulation)
    return 2880 + (period - 5) * OT_PERIOD_SECONDS + (OT_PERIOD_SECONDS - clock_s)


# ---- Name normalization ----

def _norm(name: str) -> str:
    """ASCII-normalize a player name. Dončić -> Doncic, Pöltl -> Poltl.
    PBP descriptions sometimes strip diacritics while the roster keeps
    them. Normalizing both sides makes the lookup match."""
    if not name:
        return ""
    return unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")


# ---- Substitution parsing ----

_SUB_RE = re.compile(r"SUB:\s*(.+?)\s+FOR\s+(.+?)\s*$")


def parse_sub(description: str):
    """Parse 'SUB: Landale FOR Daniels' -> ('Landale', 'Daniels').
    Returns (None, None) if the string doesn't match."""
    m = _SUB_RE.match((description or "").strip())
    if not m:
        return None, None
    return m.group(1).strip(), m.group(2).strip()


# ---- Roster lookup ----

# Particles that commonly appear in the token before the surname core
# (PBP spells "Tristan da Silva" as "da Silva", not "Silva"). Session 14
# port from scripts/build_on_off_rim_share.py._build_name_to_pid_robust
# which validated the fix on Session 12 ex#2 rim-share work.
_LC_NAME_PARTICLES = frozenset({"da", "de", "del", "della", "di", "du",
                                 "la", "le", "van", "von", "der", "den"})
# Suffixes typically appended to the surname (PBP spells "Wendell Carter Jr."
# as "Carter Jr.", not "Jr.").
_NAME_SUFFIXES = frozenset({"jr.", "jr", "sr.", "sr", "ii", "iii", "iv", "v"})


def _last_name_variants(full_name: str) -> list[str]:
    """Return every plausible "last-name" string PBP might use for this player.

    Handles multi-word last names that the old one-word split broke on:
        "Dyson Daniels"           -> ["Daniels"]
        "Tristan da Silva"        -> ["Silva", "da Silva"]
        "Wendell Carter Jr."      -> ["Jr.", "Carter Jr."]
        "Nikola Vucevic"          -> ["Vucevic"]
    """
    parts = _norm(full_name).split()
    if not parts:
        return []
    variants = [parts[-1]]  # always include the raw last word (old behavior)
    if len(parts) >= 2:
        prev = parts[-2]
        # Case A: previous token is a lowercase particle → include "particle last"
        if prev.lower() in _LC_NAME_PARTICLES:
            variants.append(f"{prev} {parts[-1]}")
        # Case B: last token is a suffix → include "name suffix"
        if parts[-1].lower() in _NAME_SUFFIXES:
            variants.append(f"{prev} {parts[-1]}")
    return variants


def build_name_to_pid(roster: list) -> dict:
    """
    Build a lookup from PBP-style name (last name alone, or 'I. Lastname'
    for ambiguous cases) to player_id. PBP uses just the last name when
    unambiguous within the team's roster; otherwise initial + last.
    Both forms are indexed. Names are ASCII-normalized so accented
    roster names match the ASCII forms PBP uses.

    Session 14 fix (Jan 1 2027): handles multi-word last names like
    "da Silva" and "Carter Jr." via _last_name_variants. The old code
    keyed on `name.split()[-1]` which mapped "Tristan da Silva" to
    "Silva" and "Wendell Carter Jr." to "Jr." — both mismatches with
    how PBP spells the name. Discovered in Session 12 ex#2 where sub
    tracking dropped players whose PBP name included a particle or
    suffix. Original local helper lived in
    scripts/build_on_off_rim_share.py._build_name_to_pid_robust.

    Returns: {"Daniels": 1630700, "D. Daniels": 1630700,
              "da Silva": <pid>, "Carter Jr.": <pid>, ...}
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

    # Remove ambiguous BARE variants (keep initial+variant forms for
    # disambiguation — matches the upstream behavior for same-last-name
    # teammates like "Jonathan Kuminga" vs "Trayce Jackson-Davis").
    for v in collisions:
        if v in lookup and not (len(v) >= 3 and v[1] == "." and v[2] == " "):
            lookup.pop(v, None)
    return lookup


# ---- Starting lineup extraction from boxscoretraditional ----

def get_starters(boxscore: dict) -> dict:
    """Return {team_id: set(player_ids)} for the Q1 starting 5 of each
    team. Reads the boxscoretraditional V2 shape: PlayerStats resultSet
    with a non-empty START_POSITION column for starters."""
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


# ---- Steal / block detection (blank-actionType pattern) ----

def is_steal(event: dict) -> bool:
    """V3 quirk: steals have actionType='' and 'STEAL' in the description.
    personId is set to the stealing defender's id."""
    if event.get("actionType") != "":
        return False
    desc = event.get("description") or ""
    return "STEAL" in desc and event.get("personId", 0)


def is_block(event: dict) -> bool:
    """V3 quirk: blocks have actionType='' and 'BLOCK' in the description.
    personId is set to the blocking defender's id."""
    if event.get("actionType") != "":
        return False
    desc = event.get("description") or ""
    return "BLOCK" in desc and event.get("personId", 0)


# ---- Schedule filtering ----

def collect_played_games(schedule: dict) -> list[dict]:
    """Walk a league_schedule.schedules_by_team dict, dedupe by game_id
    (each game appears twice — home + away), and return only Final games
    from the 30 real NBA team buckets. Mirrors the pattern in
    fetch_league_boxscores.py and fetch_league_pbp.py so every PBP
    transform processes the same set of games.

    Dec 26, 2026: PRESEASON filter added. NBA game IDs are 10 chars
    prefixed by season type:
      001 = Preseason
      002 = Regular season
      003 = All-Star
      004 = Playoffs
      005 = Play-in
    We keep 002/004/005 (regular + playoffs + play-in) and exclude 001
    (preseason) and 003 (All-Star) — they\'re Final but not meaningful
    for team-season splits. Was previously including preseason, which
    inflated per-team game counts by ~5."""
    seen = set()
    out = []
    for team_id, team_info in schedule.get("schedules_by_team", {}).items():
        if team_id not in NBA_TEAM_IDS:
            continue  # skip exhibition / preseason buckets
        for g in team_info.get("games", []):
            gid = g.get("game_id")
            if not gid or gid in seen:
                continue
            if g.get("status_code") != 3:
                continue  # not Final
            # Season-type gate — see docstring above.
            season_prefix = gid[:3] if len(gid) >= 3 else ""
            if season_prefix not in ("002", "004", "005"):
                continue
            seen.add(gid)
            out.append(g)
    return out


def collect_played_game_ids(schedule: dict) -> list[str]:
    """Convenience: collect_played_games but returns only game_ids."""
    return [g["game_id"] for g in collect_played_games(schedule)]
