"""
Download-on-demand cache for league-wide box score JSON.

The league-wide box score pipeline (fetch_league_boxscores.py) uploads
every game's 6 box score types to Cloudflare R2. The frontend reads from
R2 directly. Downstream *transforms* (e.g. transform_team_game_logs)
also need these boxscores but don't want to pay a round-trip HTTP cost
per game on every pipeline run.

This module gives transforms a thin local cache: ask for a boxscore by
game_id (and optional suffix like "-advanced"), get back a local Path.
First call for a given file downloads it from R2's public URL and
writes it to data/raw/league_boxscores/; subsequent calls hit disk.

Hawks games have a second local source: the Hawks-specific fetch_boxscore_*.py
scripts already drop files under app/public/boxscores/. We check that
directory before paying any R2 download cost, so a first-run backfill
doesn't redundantly re-download the ~80 Hawks games we already have.

The cache is correct because final-status NBA.com box scores never
change — once a game's suffix file is on disk, it's the right file
forever. In-progress games should not be cached here (the caller is
responsible for only requesting files that fetch_league_boxscores has
confirmed uploaded, i.e. games with status_code == 3).

Cache location (data/raw/league_boxscores/) is gitignored by the
existing data/raw/ rule.
"""
from __future__ import annotations

import json
from pathlib import Path

import requests

from pipeline.blob_storage import R2_PUBLIC_URL_BASE

CACHE_DIR = Path("data/raw/league_boxscores")
# The Hawks-specific fetch scripts (fetch_boxscore_traditional.py etc.)
# already drop files here. We read from this dir first for Hawks games
# so the first-run backfill doesn't redundantly re-download ~80 Hawks
# games' box scores from R2.
LEGACY_HAWKS_DIR = Path("app/public/boxscores")
_SESSION = requests.Session()  # reuse TCP connection across calls


def _blob_path(game_id: str, suffix: str) -> str:
    """R2 key for this boxscore. Mirrors fetch_league_boxscores.py layout:
    traditional has no suffix; others are '-advanced', '-hustle', etc."""
    return f"boxscores/{game_id}{suffix}.json"


def local_path(game_id: str, suffix: str = "") -> Path:
    """Where this boxscore lives (or will live) in OUR cache.

    Does not consult LEGACY_HAWKS_DIR; use ensure_local() to find a
    boxscore wherever it already exists."""
    return CACHE_DIR / f"{game_id}{suffix}.json"


def ensure_local(game_id: str, suffix: str = "") -> Path:
    """Return a local Path to this boxscore JSON, downloading from R2 if needed.

    Lookup order:
      1. Our own cache (data/raw/league_boxscores/)
      2. Hawks-only legacy dir (app/public/boxscores/)
      3. Download from R2 into our own cache

    suffix is "" for traditional, "-advanced", "-hustle", etc. (same
    convention fetch_league_boxscores.py uses for R2 keys).

    Raises on download failure. Caller gets no silent cache miss.
    """
    p = local_path(game_id, suffix)
    if p.exists():
        return p

    legacy = LEGACY_HAWKS_DIR / f"{game_id}{suffix}.json"
    if legacy.exists():
        return legacy

    url = f"{R2_PUBLIC_URL_BASE}/{_blob_path(game_id, suffix)}"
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


def load(game_id: str, suffix: str = "") -> dict:
    """Convenience: ensure_local + json.load. Most callers want this."""
    return json.loads(ensure_local(game_id, suffix).read_text())
