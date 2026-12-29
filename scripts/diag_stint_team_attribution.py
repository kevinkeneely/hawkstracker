"""
Diagnostic for the 2026-27 (player, team) pair inflation (3,063 pairs for 501
players = ~6 teams/player, impossible).

Hypothesis: build_stints uses two backends for 2026-27 — Engelmann through
Nov 17 2026, PBP after — and one of them (likely PBP) mislabels which 5 of
10 on-floor players belong to home vs away.

This script compares, for a handful of games (one early-season Engelmann-era,
one post-Nov-17 PBP-era, one recent):
  - What the stint claims as home_1..home_5 vs away_1..away_5
  - What player_games says the team_id was for each of those players in that game

If stint "home" players consistently match player_games team_id == schedule's
home_tid, Engelmann-era is clean. If PBP-era shows mismatches, backend is the
culprit.
"""
import json
from collections import Counter
from pathlib import Path

APP_PUBLIC = Path("app/public")

SEASON = "2026-27"

stints = json.load(open(APP_PUBLIC / f"stints-{SEASON}.json"))["stints"]
pg_rows = json.load(open(APP_PUBLIC / f"player_games-{SEASON}.json"))["rows"]
sched = json.load(open(APP_PUBLIC / f"league_schedule-{SEASON}.json"))

# ---- Build (player_id, game_id) → team_id map from player_games (source of truth)
pg_team = {}
for r in pg_rows:
    pg_team[(int(r["player_id"]), str(r["game_id"]))] = int(r["team_id"])

# ---- Build game_id → (home_tid, away_tid, date) from schedule
tri_to_tid = {tinfo["team_tricode"]: int(tid_s)
              for tid_s, tinfo in sched["schedules_by_team"].items()}
game_meta = {}
for tid_s, tinfo in sched["schedules_by_team"].items():
    tid = int(tid_s)
    for g in tinfo.get("games", []):
        gid = g.get("game_id")
        if not gid or g.get("status_code") != 3:
            continue
        opp_tid = tri_to_tid.get(g.get("opp_tricode", ""))
        if opp_tid is None:
            continue
        date = g.get("game_date", "?")
        if g.get("home_away") == "home":
            game_meta[str(gid)] = (tid, opp_tid, date)
        else:
            game_meta.setdefault(str(gid), (opp_tid, tid, date))

# ---- Pick sample games from different era buckets
# (Engelmann cutoff was Nov 17 2026)
sample_gids = {"early": None, "late_engelmann": None, "pbp_era_early": None, "pbp_era_recent": None}
game_ids_sorted = sorted(game_meta.keys(), key=lambda g: game_meta[g][2])
for gid in game_ids_sorted:
    date = game_meta[gid][2]
    if sample_gids["early"] is None and date < "2026-10-30":
        sample_gids["early"] = gid
    elif sample_gids["late_engelmann"] is None and "2026-11-10" <= date <= "2026-11-16":
        sample_gids["late_engelmann"] = gid
    elif sample_gids["pbp_era_early"] is None and "2026-11-20" <= date <= "2026-11-25":
        sample_gids["pbp_era_early"] = gid
    elif sample_gids["pbp_era_recent"] is None and date >= "2026-12-20":
        sample_gids["pbp_era_recent"] = gid

print("\n=== Sample game picks ===")
for label, gid in sample_gids.items():
    if gid:
        h, a, d = game_meta[gid]
        print(f"  {label:<20s} game_id={gid}  date={d}  home_tid={h}  away_tid={a}")

# ---- For each sample game: check first stint's home/away team attribution
print("\n=== Per-game stint team-attribution check ===")
HOME_COLS = [f"home_{i}" for i in range(1, 6)]
AWAY_COLS = [f"away_{i}" for i in range(1, 6)]
for label, gid in sample_gids.items():
    if not gid:
        continue
    game_stints = [s for s in stints if str(s["game_id"]) == gid]
    if not game_stints:
        print(f"\n  {label} ({gid}): NO stints found")
        continue
    h_tid, a_tid, _ = game_meta[gid]
    # Aggregate all unique players across all stints in this game, bucketed by
    # whether they appear in home_* or away_* slots.
    home_pids = set()
    away_pids = set()
    for s in game_stints:
        for c in HOME_COLS:
            if s.get(c):
                home_pids.add(int(s[c]))
        for c in AWAY_COLS:
            if s.get(c):
                away_pids.add(int(s[c]))
    print(f"\n  {label} ({gid})  home_tid={h_tid} away_tid={a_tid}  stints={len(game_stints)}")
    # For each home_pid, is their actual team (from player_games) = h_tid?
    def _check(pids, expected_tid, side):
        correct = wrong = missing = 0
        wrong_tids = Counter()
        for pid in pids:
            tid = pg_team.get((pid, gid))
            if tid is None:
                missing += 1
            elif tid == expected_tid:
                correct += 1
            else:
                wrong += 1
                wrong_tids[tid] += 1
        print(f"    {side:>4s}  n={len(pids):2d}  correct={correct:2d}  wrong={wrong:2d}  missing={missing:2d}"
              + (f"  wrong_tids={dict(wrong_tids)}" if wrong else ""))
    _check(home_pids, h_tid, "home")
    _check(away_pids, a_tid, "away")
    # Also: do home and away pid sets overlap? (They shouldn't, in a clean build)
    overlap = home_pids & away_pids
    if overlap:
        print(f"    OVERLAP  {len(overlap)} players appear in BOTH home and away stint slots: {sorted(list(overlap))[:5]}{'...' if len(overlap)>5 else ''}")

# ---- Overall: how many (pid, tid) pairs per player? Distribution.
print("\n=== Overall (player, team) pair count per player ===")
# Replicate player_team_possessions key-set only (no poss values needed)
pair_count_per_pid = Counter()
for s in stints:
    gid = str(s["game_id"])
    if gid not in game_meta:
        continue
    h, a, _ = game_meta[gid]
    for c in HOME_COLS:
        pid = s.get(c)
        if pid:
            pair_count_per_pid[(int(pid), h)] += 1
    for c in AWAY_COLS:
        pid = s.get(c)
        if pid:
            pair_count_per_pid[(int(pid), a)] += 1
teams_per_pid = Counter()
for (pid, tid), _ in pair_count_per_pid.items():
    teams_per_pid[pid] += 1
dist = Counter(teams_per_pid.values())
print(f"  distribution of teams-per-player: {dict(sorted(dist.items()))}")
print(f"  total unique (pid, tid) pairs: {len(pair_count_per_pid)}")
print(f"  total unique pids: {len(teams_per_pid)}")
# Show a few players with the most teams
print(f"\n  Top 10 players by distinct teams they appear 'on' in stints:")
for pid, n_teams in teams_per_pid.most_common(10):
    tids = [tid for (p, tid) in pair_count_per_pid if p == pid]
    name = next((r["player_name"] for r in pg_rows if int(r["player_id"]) == pid), f"pid={pid}")
    print(f"    {name:<28s}  {n_teams} teams  ({tids[:6]}{'...' if len(tids)>6 else ''})")
