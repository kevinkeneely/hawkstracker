"""
Merge Hawks-only RAPM subsets into hawksData-{season}.json.

For each Hawks player we attach two shapes:

1. player.rapm = {
       "1yr": { off, def, total, off_pctile, def_pctile, total_pctile, poss },
       "3yr": { ... },
   }
   The compact "current snapshot" shown in the main table of the RAPM tab.

2. player.rapm_history = {
       "2026-27": { ... },
       "2025-26": { ... },
       ...
   }
   Per-season Total RAPM for every year the player appears in Jerry's data,
   shown as a per-year list above the main table on each player profile.
   A season is included only when the player actually appears in that
   year's RAPM output (i.e. they were in the league and logged possessions);
   rookies' pre-NBA years simply don't exist in the dict.

Only Hawks get this data. The full league files stay on disk for potential
league-leaderboard work later.

Season routing: all paths derive from pipeline.config.SEASON. Daily cron
runs without HAWKSTRACKER_SEASON set, so it operates on the current
season (what SEASON defaults to). For past-season regens (e.g. after
running compute_rapm with --through 2025-26), run this with
HAWKSTRACKER_SEASON=2025-26 to merge the new per-season files into the
archived hawksData-2025-26.json. See followups #39 for the Dec 6 2026
case that motivated this flag.
"""
import json
from pathlib import Path
import re

from pipeline.config import SEASON

PUB = Path("app/public")
HAWKS_PATH = PUB / f"hawksData-{SEASON}.json"
RAPM_1YR_CURRENT = PUB / f"engelmann_rapm-1yr-{SEASON}.json"
RAPM_3YR_CURRENT = PUB / f"engelmann_rapm-3yr-{SEASON}.json"

# Any file matching this pattern becomes an entry in rapm_history.
RAPM_HISTORY_GLOB = "engelmann_rapm-1yr-*.json"
SEASON_FROM_PATH = re.compile(r"engelmann_rapm-1yr-(\d{4}-\d{2})\.json")

def _prior_season(s, n):
    """'2026-27' with n=2 -> '2024-25'. Walks back n years from the start year."""
    start = int(s.split('-')[0])
    return f"{start-n}-{str(start-n+1)[-2:]}"

def load(p): return json.loads(p.read_text())

def subset(p):
    """Compact per-player RAPM record used by the frontend."""
    if p is None:
        return None
    return {
        "off":          round(p["off_rapm"], 2),
        "def":          round(p["def_rapm"], 2),
        "total":        round(p["total_rapm"], 2),
        "off_pctile":   p.get("off_rapm_pctile"),
        "def_pctile":   p.get("def_rapm_pctile"),
        "total_pctile": p.get("total_rapm_pctile"),
        "poss":         p.get("possessions_played", 0),
    }

hawks_data = load(HAWKS_PATH)

# --- 1. Current-snapshot RAPM (1yr + 3yr) ---------------------------------
rapm_1yr = load(RAPM_1YR_CURRENT)
# Jan 2 2027: 3yr is optional — engelmann_rapm-3yr-<season>.json only
# exists for seasons where a 3-year window has been built. Older
# historical seasons (e.g. 2024-25) have the 1yr file but no 3yr file;
# the frontend RapmTab already handles null 3yr gracefully (Hawks path
# uses the same pattern the NonHawksRapmView uses at PlayerStatsPage.jsx
# line 237). Skip the 3yr part of the merge when the file is missing.
if RAPM_3YR_CURRENT.exists():
    rapm_3yr = load(RAPM_3YR_CURRENT)
    idx_3 = {p["player_id"]: p for p in rapm_3yr["players"]}
else:
    rapm_3yr = None
    idx_3 = {}
    print(f"[merge-rapm] 3yr file not found ({RAPM_3YR_CURRENT.name}); attaching 1yr only")
idx_1 = {p["player_id"]: p for p in rapm_1yr["players"]}

attached_current = 0
for player in hawks_data["players"]:
    pid = player["id"]
    r1, r3 = idx_1.get(pid), idx_3.get(pid)
    if r1 is None and r3 is None:
        continue
    player["rapm"] = {"1yr": subset(r1), "3yr": subset(r3)}
    attached_current += 1

# --- 2. Per-season history (every 1yr file on disk up to SEASON) ---------
# Past-season regens: exclude seasons that came AFTER the target season so
# a 2025-26 hawksData doesn't end up with 2026-27 in its history dict.
history_files = sorted(PUB.glob(RAPM_HISTORY_GLOB))
# Build { season_str: { player_id: subset } } once, then pivot per player
by_season = {}
for f in history_files:
    m = SEASON_FROM_PATH.search(f.name)
    if not m:
        continue
    season = m.group(1)
    if season > SEASON:  # lexical compare on YYYY-YY sorts chronologically
        continue
    data = load(f)
    by_season[season] = {p["player_id"]: subset(p) for p in data["players"]}

seasons_sorted_desc = sorted(by_season.keys(), reverse=True)  # newest first

history_counts = []
for player in hawks_data["players"]:
    pid = player["id"]
    history = {}
    for season in seasons_sorted_desc:
        rec = by_season[season].get(pid)
        if rec is not None:
            history[season] = rec
    if history:
        player["rapm_history"] = history
        history_counts.append((player["name"], len(history)))

# --- Provenance / metadata -----------------------------------------------
hawks_data["rapm_meta"] = {
    "source":       "Jeremias Engelmann (@JerryEngelmann), Nov 2026 snapshot",
    "method":       "sklearn.linear_model.Ridge, alpha=2000, X=±1 lineup matrix",
    "qualifier":    "500+ possessions in window for percentile rank",
    "snapshot_end": "2026-11-15",
    "windows":      {
        "1yr": {"seasons": [SEASON],                                                 "n_players": rapm_1yr["n_players"], "n_poss": rapm_1yr["n_possessions"]},
        **({"3yr": {"seasons": [_prior_season(SEASON, 2), _prior_season(SEASON, 1), SEASON], "n_players": rapm_3yr["n_players"], "n_poss": rapm_3yr["n_possessions"]}} if rapm_3yr else {}),
    },
    "history_seasons": seasons_sorted_desc,
}

HAWKS_PATH.write_text(json.dumps(hawks_data, indent=2))

print(f"[merge-rapm] season={SEASON}")
print(f"[merge-rapm] current-snapshot RAPM: {attached_current} Hawks")
print(f"[merge-rapm] per-season history: {len(seasons_sorted_desc)} seasons on disk (filtered to <= {SEASON})")
print(f"[merge-rapm] history seasons: {seasons_sorted_desc[-1]} -> {seasons_sorted_desc[0]}")
print()
print(f"{'Name':<22} {'History seasons':>16}")
for name, n in sorted(history_counts, key=lambda x: -x[1]):
    print(f"  {name:<20} {n:>14}")
print()
print(f"[merge-rapm] wrote {HAWKS_PATH}")
