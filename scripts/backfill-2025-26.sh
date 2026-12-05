#!/usr/bin/env bash
# Phase 1 backfill: make 2025-26 season work for Hawks.
#
# After this runs, the 2025-26 view works end-to-end for Atlanta Hawks.
# Non-Hawks teams on 2025-26 still show "data unavailable" states for
# Trends and BoxScore until Phase 2 (the league-wide boxscore fetch to
# R2, ~3 hours).

set -u
cd "$(dirname "$0")/.."

export HAWKSTRACKER_SEASON=2025-26

echo "=== Phase 1 backfill for 2025-26 ==="
echo

# -------------------------------------------------------------------------
# Step 1 — league_schedule-2025-26.json
# -------------------------------------------------------------------------
echo "[1/5] transform_league_schedule"
.venv/bin/python3 -m pipeline.transform_league_schedule 2>&1 | tail -2
echo

# -------------------------------------------------------------------------
# Step 2 — merge RAPM into hawksData-2025-26 (inline because the standalone
# merge_rapm_into_hawksdata.py script has hardcoded 2026-27 paths)
# -------------------------------------------------------------------------
echo "[2/5] Merge RAPM into hawksData-2025-26 (inline)"
.venv/bin/python3 << 'PYEOF'
import json, re
from pathlib import Path

PUB = Path("app/public")
SEASON = "2025-26"
HAWKS_PATH = PUB / f"hawksData-{SEASON}.json"
RAPM_1YR = PUB / f"engelmann_rapm-1yr-{SEASON}.json"
RAPM_3YR = PUB / f"engelmann_rapm-3yr-{SEASON}.json"
HISTORY_GLOB = "engelmann_rapm-1yr-*.json"
SEASON_FROM_PATH = re.compile(r"engelmann_rapm-1yr-(\d{4}-\d{2})\.json")

def _subset(p):
    if p is None: return None
    return {
        "off":          round(p["off_rapm"], 2),
        "def":          round(p["def_rapm"], 2),
        "total":        round(p["total_rapm"], 2),
        "off_pctile":   p.get("off_rapm_pctile"),
        "def_pctile":   p.get("def_rapm_pctile"),
        "total_pctile": p.get("total_rapm_pctile"),
        "poss":         p.get("poss"),
    }

def _history_subset(p):
    if p is None: return None
    return {
        "total":        round(p["total_rapm"], 2),
        "total_pctile": p.get("total_rapm_pctile"),
        "poss":         p.get("poss"),
    }

hawks = json.loads(HAWKS_PATH.read_text())

# 1yr snapshot (required)
r1 = {p["player_id"]: _subset(p) for p in json.loads(RAPM_1YR.read_text())["players"]}

# 3yr snapshot (optional — may not exist for past seasons)
r3 = {}
if RAPM_3YR.exists():
    r3 = {p["player_id"]: _subset(p) for p in json.loads(RAPM_3YR.read_text())["players"]}
    print(f"  3yr file found: {len(r3)} players")
else:
    print(f"  3yr file missing for {SEASON} — only 1yr RAPM will be attached")

# Per-season history across every 1yr file on disk
by_season = {}
for f in PUB.glob(HISTORY_GLOB):
    m = SEASON_FROM_PATH.search(f.name)
    if not m: continue
    s = m.group(1)
    data = json.loads(f.read_text())
    by_season[s] = {p["player_id"]: _history_subset(p) for p in data["players"]}

attached = 0
for player in hawks["players"]:
    pid = player["id"]
    player["rapm"] = {"1yr": r1.get(pid), "3yr": r3.get(pid)}
    history = {}
    for s, pool in by_season.items():
        rec = pool.get(pid)
        if rec is not None:
            history[s] = rec
    if history:
        player["rapm_history"] = history
        attached += 1

HAWKS_PATH.write_text(json.dumps(hawks))
print(f"  attached rapm to {len(hawks['players'])} players ({attached} with history); wrote {HAWKS_PATH}")
PYEOF
echo

# -------------------------------------------------------------------------
# Step 3 — per-team game logs; expect WARNs for non-Hawks games
# -------------------------------------------------------------------------
echo "[3/5] transform_team_game_logs (expect WARNs for non-Hawks games)"
.venv/bin/python3 -m pipeline.transform_team_game_logs 2>&1 | grep -v "^\[team-game-logs\] WARN" | tail -3
echo "  Trimming sparse non-Hawks 2025-26 team_game_logs files..."
.venv/bin/python3 << 'PYEOF'
import json
from pathlib import Path
d = Path("app/public/team_game_logs")
kept, trimmed = 0, 0
for f in d.glob("*-2025-26.json"):
    try:
        data = json.loads(f.read_text())
        gp = len(data.get("team", {}).get("games", []))
        if gp < 30:
            f.unlink()
            trimmed += 1
        else:
            kept += 1
            print(f"    kept {f.name} ({gp} games)")
    except Exception as e:
        print(f"    error on {f.name}: {e}")
print(f"  Trimmed {trimmed} sparse files, kept {kept}")
PYEOF
echo

# -------------------------------------------------------------------------
# Step 4 — team rosters for 2025-26 (fetch ~30 NBA calls + transform)
# -------------------------------------------------------------------------
echo "[4/5] fetch_team_rosters + transform_team_rosters (~30 sec NBA fetch)"
.venv/bin/python3 -m pipeline.fetch_team_rosters 2>&1 | tail -3
.venv/bin/python3 -m pipeline.transform_team_rosters 2>&1 | tail -3
echo

# -------------------------------------------------------------------------
# Step 5 — per-team lineups fetch (~5 min, ~270 NBA.com calls)
# -------------------------------------------------------------------------
echo "[5/5] transform_league_lineups (~5 min NBA.com fetch)"
.venv/bin/python3 -m pipeline.transform_league_lineups 2>&1 | tail -3
echo

# -------------------------------------------------------------------------
# Verification
# -------------------------------------------------------------------------
echo "=== Verification ==="
echo -n "league_schedule-2025-26.json: "; [ -f app/public/league_schedule-2025-26.json ] && echo "✓ $(wc -c < app/public/league_schedule-2025-26.json) bytes" || echo "✗ MISSING"
echo -n "hawksData-2025-26.json has rapm: "; .venv/bin/python3 -c "import json;d=json.load(open('app/public/hawksData-2025-26.json'));print('✓' if 'rapm' in d['players'][0] else '✗')"
echo -n "team_game_logs/1610612737-2025-26.json: "; [ -f app/public/team_game_logs/1610612737-2025-26.json ] && echo "✓ $(wc -c < app/public/team_game_logs/1610612737-2025-26.json) bytes" || echo "✗ MISSING"
echo -n "team_rosters-2025-26.json: "; [ -f app/public/team_rosters-2025-26.json ] && echo "✓ $(wc -c < app/public/team_rosters-2025-26.json) bytes" || echo "✗ MISSING"
echo -n "lineups/2025-26/1610612737/latest-5man.json: "; [ -f app/public/lineups/2025-26/1610612737/latest-5man.json ] && echo "✓ exists" || echo "✗ MISSING"
echo
echo "Phase 1 complete. If all verifications passed, 2025-26 view should now work for Hawks."
