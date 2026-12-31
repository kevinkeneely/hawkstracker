"""Rate-limit-safe, resumable NBA.com backfill runner (reviewer-provided, Session 11).

Safe to Ctrl+C. Skips valid JSON files already on disk. Writes atomically via
.tmp + os.replace so interrupted runs never leave half-written files. Trips a
circuit breaker on repeated 429s. Logs failures to a JSONL manifest so you can
retry only the stubborn endpoints later.

Usage:
    from scripts.run_resumable_backfill import run_resumable_backfill
    tasks = [{"key": "clutch:1630162:2024-25", "out_path": "...", <extra>}, ...]
    def fetch_fn(task): ...  # your NBA.com callable
    run_resumable_backfill(tasks, fetch_fn, dry_run=True)   # inspect first
    run_resumable_backfill(tasks, fetch_fn)                 # execute
"""
import json
import os
import random
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any


def is_valid_json_file(path: Path, min_bytes: int = 32) -> bool:
    """Return True only if `path` exists, meets size floor, and parses as JSON."""
    if not path.exists() or path.stat().st_size < min_bytes:
        return False
    try:
        with path.open("r", encoding="utf-8") as f:
            json.load(f)
        return True
    except (json.JSONDecodeError, OSError):
        return False


def atomic_write_json(path: Path, payload: Any) -> None:
    """Write JSON via temp file + atomic replace so interrupted runs stay clean."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, path)


def run_resumable_backfill(
    tasks: list[dict[str, Any]],
    fetch_fn: Callable[[dict[str, Any]], Any],
    failures_log: str = "data/derived/backfill_2024_25_failures.jsonl",
    base_delay_s: float = 1.25,
    jitter_s: float = 0.55,
    max_retries: int = 4,
    cooldown_base_s: float = 20.0,
    max_consecutive_failures: int = 8,
    dry_run: bool = False,
) -> dict[str, int]:
    """Execute rate-limit-safe fetches, skipping valid JSON files already on disk.

    Each task dict must include:
        - `key`: unique identifier (e.g. "player_clutch:1630700:2024-25")
        - `out_path`: destination JSON path
    Any extra keys in `task` are passed directly into `fetch_fn(task)`.
    """
    log_path = Path(failures_log)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    pending = [t for t in tasks if not is_valid_json_file(Path(t["out_path"]))]
    skipped = len(tasks) - len(pending)
    print(f"[backfill] total={len(tasks)} skipped_valid={skipped} pending={len(pending)}")
    if dry_run or not pending:
        return {"total": len(tasks), "skipped": skipped, "succeeded": 0, "failed": 0}

    succeeded = 0
    failed = 0
    consecutive_failures = 0

    for idx, task in enumerate(pending, start=1):
        out_path = Path(task["out_path"])
        key = task["key"]
        done = False
        last_err = ""

        for attempt in range(1, max_retries + 1):
            try:
                payload = fetch_fn(task)
                atomic_write_json(out_path, payload)
                succeeded += 1
                consecutive_failures = 0
                done = True
                print(f"[{idx}/{len(pending)}] OK   {key}")
                break
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"
                err_lower = last_err.lower()
                is_rate_limit = (
                    "429" in err_lower
                    or "rate" in err_lower
                    or "timeout" in err_lower
                    or "read timed out" in err_lower
                )
                wait_s = (
                    cooldown_base_s * (2 ** (attempt - 1))
                    if is_rate_limit
                    else 3.0 * attempt
                ) + random.uniform(0.5, 2.5)
                print(
                    f"[{idx}/{len(pending)}] RETRY {attempt}/{max_retries} "
                    f"{key} ({last_err}) -> sleeping {wait_s:.1f}s"
                )
                time.sleep(wait_s)

        if not done:
            failed += 1
            consecutive_failures += 1
            with log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"key": key, "out_path": str(out_path), "error": last_err}) + "\n")
            print(f"[{idx}/{len(pending)}] FAIL {key} (logged to {log_path})")

            if consecutive_failures >= max_consecutive_failures:
                print(
                    f"[backfill] circuit breaker tripped after "
                    f"{consecutive_failures} consecutive failures; rerun later to resume."
                )
                break

        time.sleep(base_delay_s + random.uniform(0.0, jitter_s))

    print(
        f"[backfill] done: succeeded={succeeded} failed={failed} "
        f"skipped={skipped} remaining={len(pending) - succeeded}"
    )
    return {
        "total": len(tasks),
        "skipped": skipped,
        "succeeded": succeeded,
        "failed": failed,
    }
