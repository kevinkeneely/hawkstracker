"""
Download-on-demand cache for league-wide play-by-play v3 JSON.

Mirror of league_box_cache.py, scoped to the PBP namespace. The fetcher
(fetch_league_pbp.py) uploads every game's PBP v3 to Cloudflare R2 at
pbp/<SEASON>/<game_id>.json. Downstream transforms (clutch, per-quarter,
lineup, event-sequence analytics) read via this cache so they don't pay
a round-trip HTTP cost per game on every pipeline run.

Lookup order per call:
  1. Our own cache (data/raw/league_pbp/<SEASON>/)
  2. Download from R2 into our own cache

Final-status NBA.com play-by-play never changes — once a game's PBP is
on disk, it's the right file forever. In-progress games should not be
requested here (caller is responsible for only asking for games whose
PBP has been uploaded, i.e. games with status_code == 3).

Namespaced by season (pbp/<SEASON>/) to match the R2 layout decided in
the Phase 1 plan (folder-level housekeeping — one prefix scan lists
all 2025-26 PBP files).

Cache location (data/raw/league_pbp/) is gitignored by the existing
data/raw/ rule.
"""
from __future__ import annotations

import json
from pathlib import Path

import requests

from pipeline.blob_storage import R2_PUBLIC_URL_BASE
from pipeline.config import SEASON

# Default CACHE_DIR kept for back-compat (unused internally; some callers
# import it). All API functions now accept an optional season=... kwarg.
CACHE_DIR = Path("data/raw/league_pbp") / SEASON
_SESSION = requests.Session()  # reuse TCP connection across calls


def _cache_dir(season: str) -> Path:
    return Path("data/raw/league_pbp") / season


def _blob_path(game_id: str, season: str = SEASON) -> str:
    """R2 key for this game's PBP. Mirrors fetch_league_pbp.py layout."""
    return f"pbp/{season}/{game_id}.json"


def local_path(game_id: str, season: str = SEASON) -> Path:
    """Where this PBP lives (or will live) in our cache."""
    return _cache_dir(season) / f"{game_id}.json"


def ensure_local(game_id: str, season: str = SEASON) -> Path:
    """Return a local Path to this PBP JSON, downloading from R2 if needed.

    Raises on download failure. Caller gets no silent cache miss.
    """
    p = local_path(game_id, season=season)
    if p.exists():
        return p

    url = f"{R2_PUBLIC_URL_BASE}/{_blob_path(game_id, season=season)}"
    resp = _SESSION.get(url, timeout=30)
    if resp.status_code != 200:
        raise RuntimeError(
            f"Failed to download {url}: HTTP {resp.status_code}"
        )
    # Validate it's actually JSON before writing (cheap defense against
    # an R2 edge case returning HTML error pages with 200).
    try:
        json.loads(resp.content)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"R2 returned non-JSON for {url}: {e}")

    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(resp.content)
    return p


def load(game_id: str, season: str = SEASON) -> dict:
    """Convenience: ensure_local + json.load. Most callers want this."""
    return json.loads(ensure_local(game_id, season=season).read_text())
