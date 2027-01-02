"""
Aggregate Hawks players' shots into named zones and merge into hawksData.json.

Reads: data/shots/<player_id>.json (one file per Hawks player, written by
       transform_shots.py — array of {x, y, made, type, dist, zone})
Reads+writes: app/public/hawksData.json (adds player.zones to each player)
Reads+writes: app/public/league_leaderboards-<SEASON>.json (adds .pctile to
each zone's {fga, fgm, pct} block for every player — so non-Hawks player
profiles can render Shot Zones bars with the same pctile coloring as Hawks).

Must run AFTER transform.py (which writes hawksData.json) and after
transform_shots.py (which writes the per-player shot files).

Stores 7 zone keys: 5 "display" zones used by the profile chips, plus
l_corner_3 / r_corner_3 split-out variants reserved for the league
leaderboards (where left-vs-right asymmetry becomes a sortable stat).
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from pipeline.config import HAWKS_DATA_FILENAME, SEASON
HAWKS_DATA = Path("app/public") / HAWKS_DATA_FILENAME
SHOTS_DIR = Path("data/shots")
LEAGUE_LEADERBOARDS = Path("app/public") / f"league_leaderboards-{SEASON}.json"

# Zones that get a league percentile attached (for the player profile bars).
# Left/right corner-3 splits stay unranked — the combined corner_3 is what
# the profile UI shows.
PCTILE_ZONES = ["at_rim", "paint", "mid", "corner_3", "above_break_3"]

# Minimum FGA for a league player to be included in that zone's percentile
# pool. Filters out small-sample noise early-season while still being
# permissive enough to populate a pool once teams play ~10 games.
MIN_ZONE_FGA = 5

# Map NBA.com's SHOT_ZONE_BASIC values → our internal bucket name.
# Note: Left/Right Corner 3 map to their own buckets here; we SYNTHESIZE
# the combined "corner_3" bucket after aggregation.
ZONE_MAP = {
    "Restricted Area":         "at_rim",
    "In The Paint (Non-RA)":   "paint",
    "Mid-Range":               "mid",
    "Left Corner 3":           "l_corner_3",
    "Right Corner 3":          "r_corner_3",
    "Above the Break 3":       "above_break_3",
    # "Backcourt" shots (half-court heaves) intentionally skipped
}

# Every zone key we expect in the final output (both profile + leaderboard use)
OUTPUT_KEYS = [
    "at_rim", "paint", "mid",
    "corner_3",          # synthesized: l_corner_3 + r_corner_3
    "l_corner_3", "r_corner_3",
    "above_break_3",
]


def compute_zones_for_player(player_id: int, season: str = SEASON) -> dict | None:
    """Read one player's shot file, return {zone_key: {fga, fgm, pct}} or None."""
    shot_file = SHOTS_DIR / f"{player_id}-{season}.json"
    if not shot_file.exists():
        return None

    shots = json.loads(shot_file.read_text())

    totals = defaultdict(lambda: {"fga": 0, "fgm": 0})
    for shot in shots:
        bucket = ZONE_MAP.get(shot.get("zone"))
        if bucket is None:
            continue
        totals[bucket]["fga"] += 1
        totals[bucket]["fgm"] += shot.get("made", 0)

    # Synthesize combined corner_3 from left + right
    totals["corner_3"]["fga"] = totals["l_corner_3"]["fga"] + totals["r_corner_3"]["fga"]
    totals["corner_3"]["fgm"] = totals["l_corner_3"]["fgm"] + totals["r_corner_3"]["fgm"]

    # Ensure every output key is present (even if 0 attempts) so UI code
    # can render consistently rather than conditionally hiding zones.
    zones = {}
    for key in OUTPUT_KEYS:
        fga = totals[key]["fga"]
        fgm = totals[key]["fgm"]
        zones[key] = {
            "fga": fga,
            "fgm": fgm,
            "pct": round(fgm / fga, 4) if fga > 0 else None,
        }
    return zones


def build_league_pools(season: str = SEASON):
    """Read league leaderboards and return {zone: sorted list of pcts}."""
    league_leaderboards_path = Path("app/public") / f"league_leaderboards-{season}.json"
    if not league_leaderboards_path.exists():
        return {z: [] for z in PCTILE_ZONES}
    league = json.loads(league_leaderboards_path.read_text())
    pools = {z: [] for z in PCTILE_ZONES}
    for p in league.get("players", []):
        zones = p.get("zones") or {}
        for z in PCTILE_ZONES:
            zd = zones.get(z) or {}
            fga = zd.get("fga") or 0
            pct = zd.get("pct")
            if fga >= MIN_ZONE_FGA and pct is not None:
                pools[z].append(pct)
    for z in pools:
        pools[z].sort()
    return pools


def compute_pctile(value, pool):
    """Return 0-1 percentile rank of value in pool (strictly-below convention,
    matching transform.py's percentile style)."""
    if value is None or not pool:
        return None
    below = sum(1 for v in pool if v < value)
    return below / len(pool)


def run(season: str = SEASON):
    hawks_data_path = Path("app/public") / f"hawksData-{season}.json"
    league_leaderboards_path = Path("app/public") / f"league_leaderboards-{season}.json"
    data = json.loads(hawks_data_path.read_text())
    players = data.get("players", [])

    pools = build_league_pools(season=season)

    updated = 0
    skipped = 0
    for player in players:
        zones = compute_zones_for_player(player["id"], season=season)
        if zones is None:
            skipped += 1
            continue
        # Attach league-pool percentile to each ranked zone.
        for z in PCTILE_ZONES:
            zd = zones.get(z) or {}
            zd["pctile"] = compute_pctile(zd.get("pct"), pools[z])
        player["zones"] = zones
        updated += 1

    hawks_data_path.write_text(json.dumps(data, indent=2))
    pool_sizes = {z: len(pools[z]) for z in PCTILE_ZONES}
    print(f"[shot-zones] updated {updated} players ({skipped} skipped — no shot file)")
    print(f"[shot-zones] league pools: {pool_sizes}")

    # Dec 7 2026: also enrich league_leaderboards.json with the same
    # pctiles, so non-Hawks player profiles (NonHawksProfile) can render
    # Shot Zones bars with coloring. The pools above already include every
    # qualifying league player; reuse them to compute pctiles in place for
    # all 437+ players' 5 ranked zones. Idempotent: the next run reads the
    # already-enriched file and computes identical pctiles against the
    # same pcts. See post-launch followup for Dec 7 Shot Zones fix.
    if league_leaderboards_path.exists():
        league = json.loads(league_leaderboards_path.read_text())
        enriched = 0
        for lp in league.get("players", []):
            zones = lp.get("zones") or {}
            for z in PCTILE_ZONES:
                zd = zones.get(z)
                if zd is None:
                    continue
                zd["pctile"] = compute_pctile(zd.get("pct"), pools[z])
            enriched += 1
        league_leaderboards_path.write_text(json.dumps(league, indent=2))
        print(f"[shot-zones] enriched {enriched} players in {league_leaderboards_path.name}")
    else:
        print(f"[shot-zones] skipped league enrichment — {league_leaderboards_path.name} not found")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Transform shot zones for a season.")
    parser.add_argument(
        "--season",
        default=SEASON,
        metavar="YYYY-YY",
        help=f"Season to transform (default: {SEASON} from pipeline.config).",
    )
    args = parser.parse_args()
    run(season=args.season)