"""
Merge Hawks-only RAPM subset into hawksData-2026-27.json.

Pulls each Hawks player's RAPM record from both windows and attaches as:
    player.rapm = {
        "1yr": { off, def, total, off_pctile, def_pctile, total_pctile, poss },
        "3yr": { ... },
    }
Only Hawks get this; the full league file stays on disk for the Player Stats
RAPM tab to load on demand.
"""
import json
from pathlib import Path

PUB = Path("app/public")
HAWKS_PATH = PUB / "hawksData-2026-27.json"
RAPM_1YR_PATH = PUB / "engelmann_rapm-1yr-2026-27.json"
RAPM_3YR_PATH = PUB / "engelmann_rapm-3yr-2026-27.json"

def load(p): return json.loads(p.read_text())

hawks_data = load(HAWKS_PATH)
rapm_1yr = load(RAPM_1YR_PATH)
rapm_3yr = load(RAPM_3YR_PATH)

# index-by-player-id for O(1) lookup
idx_1 = {p["player_id"]: p for p in rapm_1yr["players"]}
idx_3 = {p["player_id"]: p for p in rapm_3yr["players"]}

def subset(p):
    """Extract just the fields the frontend needs."""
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

attached = 0
for player in hawks_data["players"]:
    pid = player["id"]
    r1 = idx_1.get(pid)
    r3 = idx_3.get(pid)
    if r1 is None and r3 is None:
        continue
    player["rapm"] = {
        "1yr": subset(r1),
        "3yr": subset(r3),
    }
    attached += 1

# Also record provenance so a future reader knows where this came from
hawks_data["rapm_meta"] = {
    "source":       "Jeremias Engelmann (@JerryEngelmann), Nov 2026 snapshot",
    "method":       "sklearn.linear_model.Ridge, alpha=2000, X=±1 lineup matrix",
    "qualifier":    "500+ possessions in window for percentile rank",
    "snapshot_end": "2026-11-15",
    "windows":      {
        "1yr": {"seasons": ["2026-27"],                           "n_players": rapm_1yr["n_players"], "n_poss": rapm_1yr["n_possessions"]},
        "3yr": {"seasons": ["2024-25", "2025-26", "2026-27"],     "n_players": rapm_3yr["n_players"], "n_poss": rapm_3yr["n_possessions"]},
    },
}

HAWKS_PATH.write_text(json.dumps(hawks_data, indent=2))
print(f"[merge-rapm] attached RAPM to {attached} Hawks players")
print(f"[merge-rapm] 1yr pool: {rapm_1yr['n_players']} players / {rapm_1yr['n_possessions']:,} poss")
print(f"[merge-rapm] 3yr pool: {rapm_3yr['n_players']} players / {rapm_3yr['n_possessions']:,} poss")
print(f"[merge-rapm] wrote {HAWKS_PATH}")

# Show the Hawks players with RAPM, sorted by 3yr total:
hawks_with_rapm = [p for p in hawks_data["players"] if "rapm" in p]
hawks_with_rapm.sort(key=lambda p: (p["rapm"]["3yr"] or {"total": -99})["total"], reverse=True)
print()
print(f"{'Name':<22} {'1yr Total':>10} {'3yr Total':>10}")
for p in hawks_with_rapm:
    r1 = p["rapm"]["1yr"]
    r3 = p["rapm"]["3yr"]
    t1 = f'{r1["total"]:+.2f}' if r1 else '  —  '
    t3 = f'{r3["total"]:+.2f}' if r3 else '  —  '
    print(f'{p["name"]:<22} {t1:>10} {t3:>10}')
