"""Session 11 (Dec 30 2026): resumable 2024-25 Hawks + team backfill.

Reviewer-provided. 16 HTTP calls total:
- 8 PLAYER_ENDPOINTS filtered to ATL
- 8 TEAM_ENDPOINTS all 30 teams

Finishes in ~30 seconds absent 429s. Safe to Ctrl+C and re-run.
snapshot_date is PINNED to 2025-04-15 (end of 2024-25 regular season) so
re-runs match existing files instead of creating fresh YYYY-MM-DD snapshots.

Usage:
    PYTHONPATH=. python3 scripts/backfill_2024_25_hawks.py --dry-run
    PYTHONPATH=. python3 scripts/backfill_2024_25_hawks.py 2>&1 | tee data/derived/backfill_2024_25.log
"""
import sys
from pathlib import Path
from typing import Any

from pipeline.config import (
    ATLANTA_TEAM_ID,
    PLAYER_ENDPOINTS,
    RAW_DATA_DIR,
    TEAM_ENDPOINTS,
)
from pipeline.fetch import (
    fetch_endpoint,
    fetch_team_endpoint,
    _fetch_base_totals,
    _fetch_league_base,
    _fetch_league_advanced,
    _fetch_team_roster,
)
from scripts.run_resumable_backfill import is_valid_json_file, run_resumable_backfill


def _existing_snapshot(season_dir: Path, friendly_name: str) -> Path | None:
    """Return any already-valid dated snapshot for `friendly_name` so reruns skip it."""
    for candidate in sorted(season_dir.glob(f"{friendly_name}_*.json")):
        if is_valid_json_file(candidate):
            return candidate
    return None


def build_2024_25_tasks(
    season: str = "2024-25",
    snapshot_date: str = "2025-04-15",
    team_id: int = ATLANTA_TEAM_ID,
) -> list[dict[str, Any]]:
    """Build resumable task list for the 8 Hawks PLAYER_ENDPOINTS and 8 TEAM_ENDPOINTS."""
    season_dir = Path(RAW_DATA_DIR) / season
    tasks: list[dict[str, Any]] = []

    for friendly_name, measure_type in PLAYER_ENDPOINTS:
        existing = _existing_snapshot(season_dir, friendly_name)
        out_path = existing or (season_dir / f"{friendly_name}_{snapshot_date}.json")
        tasks.append(
            {
                "key": f"player:{friendly_name}:{season}:{team_id}",
                "kind": "player",
                "friendly_name": friendly_name,
                "measure_type": measure_type,
                "season": season,
                "team_id": team_id,
                "out_path": str(out_path),
            }
        )

    for friendly_name, measure_type in TEAM_ENDPOINTS:
        existing = _existing_snapshot(season_dir, friendly_name)
        out_path = existing or (season_dir / f"{friendly_name}_{snapshot_date}.json")
        tasks.append(
            {
                "key": f"team:{friendly_name}:{season}",
                "kind": "team",
                "friendly_name": friendly_name,
                "measure_type": measure_type,
                "season": season,
                "out_path": str(out_path),
            }
        )

    # Session 11: extra one-off endpoints that transform.py needs beyond PLAYER/TEAM.
    for friendly_name, kind in [
        ("totals",           "player_totals"),
        ("league_base",      "league_base"),
        ("league_advanced",  "league_advanced"),
        ("team_roster",      "team_roster"),
    ]:
        existing = _existing_snapshot(season_dir, friendly_name)
        out_path = existing or (season_dir / f"{friendly_name}_{snapshot_date}.json")
        tasks.append(
            {
                "key": f"{kind}:{friendly_name}:{season}",
                "kind": kind,
                "friendly_name": friendly_name,
                "season": season,
                "team_id": team_id,
                "out_path": str(out_path),
            }
        )

    return tasks


def fetch_fn(task: dict[str, Any]) -> Any:
    """Dispatch each task dict to the matching pipeline.fetch callable."""
    if task["kind"] == "player":
        return fetch_endpoint(
            task["friendly_name"],
            task["measure_type"],
            season=task["season"],
            team_id=task["team_id"],
        )
    if task["kind"] == "team":
        return fetch_team_endpoint(
            task["friendly_name"],
            task["measure_type"],
            season=task["season"],
        )
    if task["kind"] == "player_totals":
        return _fetch_base_totals(season=task["season"], team_id=task["team_id"])
    if task["kind"] == "league_base":
        return _fetch_league_base(season=task["season"])
    if task["kind"] == "league_advanced":
        return _fetch_league_advanced(season=task["season"])
    if task["kind"] == "team_roster":
        return _fetch_team_roster(season=task["season"], team_id=task["team_id"])
    raise ValueError(f"Unknown task kind: {task['kind']!r}")


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    tasks = build_2024_25_tasks()
    # fetch_endpoint / fetch_team_endpoint already sleep RATE_LIMIT_SLEEP = 1.0s internally
    run_resumable_backfill(
        tasks,
        fetch_fn=fetch_fn,
        failures_log="data/derived/backfill_2024_25_hawks_failures.jsonl",
        base_delay_s=0.35,
        jitter_s=0.35,
        dry_run=dry,
    )
