# #22 Phase 3 — Pre-tipoff snapshot poller — execution plan

**Opened Dec 7, 2026. Ready for a fresh session to execute.**

## Goal

Add a third snapshot cadence (after AM 2am + PM 12:30pm) that catches late-breaking injury news in the 30-40 min before tip. The official NBA injury report updates 4-6pm ET on gamedays and late scratches land in the hour before tip — a 12:30pm snapshot misses both. Pre-tipoff becomes the **official** prediction for calibration scoring (#21). AM/PM kept for prediction-evolution tracking.

## Design decisions (settled Dec 7)

1. **Schedule:** new launchd job `com.hawkstracker.pretipoff` running every 10 min, 2:30pm-11pm ET
2. **Per-game trigger:** poller reads `league_schedule-<SEASON>.json`, filters to games with `status_code === 1` (scheduled) and `game_date_time_est` within next 30-40 min, fires one snapshot per matching game
3. **Snapshot mechanism:** extend existing `pipeline/snapshot_predictions.mjs` with `--game-id <id>` single-game mode (rather than a new script — one source of truth)
4. **Snapshot tag:** new `run: "pre_tipoff"` field (alongside existing `run: "am"|"pm"`)
5. **Idempotency:** before writing, check the `.jsonl` for a `pre_tipoff` line with `ts` within the last 15 min for this game_id — skip if present. Prevents duplicate snapshots when a cron fire overlaps with a successful previous run.
6. **Official-for-calibration:** when #22 Phase 4 lands (`score_predictions.mjs`), it picks the latest `pre_tipoff` snapshot as the official prediction. Falls back to latest `pm`, then `am`, if no `pre_tipoff` exists (game that tipped before poller fired, or poller was down).

## Files to touch

- `pipeline/snapshot_predictions.mjs` — add CLI arg parsing: accept optional `--game-id <id>` + `--kind pre_tipoff`. When both passed, skip the schedule-walk and snapshot just that one game with the supplied `run` tag. When neither passed, existing AM/PM behavior unchanged.
- `scripts/pretipoff-poll.sh` — NEW. Reads `league_schedule-<SEASON>.json`, filters by `status_code === 1` + tip time 30-40 min out, runs `node pipeline/snapshot_predictions.mjs --game-id <id> --kind pre_tipoff` for each match. Logs stdout/stderr to `~/Library/Logs/hawkstracker-pretipoff.log`.
- `~/Library/LaunchAgents/com.hawkstracker.pretipoff.plist` — NEW launchd plist. `StartInterval: 600` (10 min). Only fires between 2:30pm and 11pm ET by wrapping the script in a `date +%H`-gated early-exit (simpler than StartCalendarInterval for a window).
- `scripts/daily-refresh.sh` — NO change. AM/PM runs unchanged; pre-tipoff is a separate cadence.

## Idempotency check (sketch)

```js
// In snapshot_predictions.mjs, when run === "pre_tipoff":
const existingLines = existsSync(path) ? readFileSync(path, "utf8").trim().split("\n") : [];
const recentPreTipoff = existingLines
  .map(l => JSON.parse(l))
  .filter(s => s.run === "pre_tipoff" && s.game_id === gameId)
  .sort((a, b) => b.ts.localeCompare(a.ts))[0];
if (recentPreTipoff && (Date.now() - new Date(recentPreTipoff.ts)) < 15 * 60 * 1000) {
  console.log(`[skip] pre_tipoff for ${gameId} already taken ${recentPreTipoff.ts}`);
  return;
}
```

## Verification steps (before shipping)

1. Run `node pipeline/snapshot_predictions.mjs --game-id <a_scheduled_game_id> --kind pre_tipoff` manually; confirm one `pre_tipoff` line appends to the right `.jsonl`.
2. Run it twice in a row; confirm the second call skips via the idempotency guard.
3. Run `bash scripts/pretipoff-poll.sh` manually when games are in the window; confirm it picks up the right games and nothing else.
4. Install the launchd plist with `launchctl load ~/Library/LaunchAgents/com.hawkstracker.pretipoff.plist`; tail the log for a few hours to confirm it fires and does the right thing.

## Open questions (flag during execution, don't pre-decide)

- **Tip-window math:** NBA's `game_date_time_est` is ISO. Confirm what timezone the Mac launchd runs in and that the 30-40 min window arithmetic is right in both ET and the shell's local TZ.
- **Games postponed mid-window:** `status_code` can flip from 1 to something else (postponed). If the poll already took a pre_tipoff snapshot and the game then postpones, the snapshot stays on disk. #22 Phase 4's `score_predictions.mjs` will need to handle "snapshot exists for a game that never actually happened" — probably by only joining snapshots whose `game_id` appears in the completed-games list.
- **Log rotation:** `~/Library/Logs/hawkstracker-pretipoff.log` could grow. Simplest answer: nothing now, revisit if it hits 100MB.

## What this unblocks

- #22 Phase 4 (`score_predictions.mjs`) — joins pre_tipoff snapshots to actual box scores
- #21 (calibration reliability diagram) — reads Phase 4's `scored_predictions-<SEASON>.jsonl`

## Estimated effort

One focused session. ~90 min if nothing surprises.
