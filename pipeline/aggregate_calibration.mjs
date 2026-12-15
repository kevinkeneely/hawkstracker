#!/usr/bin/env node
/**
 * #21 calibration aggregator — Dec 15 PM.
 *
 * Reads app/public/scored_predictions-<SEASON>.jsonl (produced daily by
 * score_predictions.mjs, #22 Phase 4) and writes a small summary JSON
 * at app/public/calibration-<SEASON>.json. The BoxScorePage callout +
 * reliability diagram both read this summary instead of parsing the
 * 3.8MB raw JSONL on every page view.
 *
 * Pre-aggregation design choice (Dec 15 PM):
 *   - Raw JSONL ≈ 3.8MB (gzips to ~800KB) — tolerable one-off but wasteful
 *     when rendered on every upcoming-game BoxScorePage.
 *   - Pre-aggregated summary ≈ ~1KB — negligible fetch, instant render,
 *     one source of truth for the bucket math (no risk of the frontend
 *     and a future backend calibration viz drifting on bucketing rules).
 *
 * Bucket math matches CalibrationDiagram.jsx v1 exactly:
 *   - 10% bins (10 buckets)
 *   - pre_tipoff > pm > am cascade per game to pick the "official" prediction
 *   - Skip replayed snapshots (inputs_as_of present = re-derived from
 *     historical state, not a live prediction we actually showed users)
 *
 * Output shape (stable; frontend depends on this):
 *   {
 *     season, generated_at, total_games,
 *     by_run: { pre_tipoff: 14, pm: 56, am: 0 },
 *     bucket_width: 0.10,
 *     buckets: [
 *       { lo, hi, mid, n, wins, actual_rate, avg_pred }, ...
 *     ]
 *   }
 */

import { readFileSync, writeFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = dirname(fileURLToPath(import.meta.url))
const ROOT = join(__dirname, '..')

const SEASON = process.env.HAWKSTRACKER_SEASON || '2026-27'
const BUCKET_WIDTH = 0.10
const RUN_PRIORITY = { pre_tipoff: 3, pm: 2, am: 1 }

const scoredPath = join(ROOT, `app/public/scored_predictions-${SEASON}.jsonl`)
const outPath    = join(ROOT, `app/public/calibration-${SEASON}.json`)

const raw = readFileSync(scoredPath, 'utf8')
const rows = []
for (const line of raw.split('\n')) {
  const t = line.trim()
  if (!t) continue
  try { rows.push(JSON.parse(t)) } catch { /* skip malformed */ }
}

// Pick the "official" prediction per game using the cascade.
const byGame = new Map()
for (const r of rows) {
  if (r.replayed) continue
  const pri = RUN_PRIORITY[r.run] || 0
  if (pri === 0) continue
  const prior = byGame.get(r.game_id)
  if (!prior || pri > (RUN_PRIORITY[prior.run] || 0)) {
    byGame.set(r.game_id, r)
  }
}
const official = Array.from(byGame.values())

// Count by run tag so the frontend can show the mix honestly.
const byRun = { pre_tipoff: 0, pm: 0, am: 0 }
for (const r of official) byRun[r.run] = (byRun[r.run] || 0) + 1

// Bucket by predicted win_prob_home.
const nBuckets = Math.round(1 / BUCKET_WIDTH)
const buckets = []
for (let i = 0; i < nBuckets; i++) {
  const lo = i * BUCKET_WIDTH
  const hi = lo + BUCKET_WIDTH
  buckets.push({ lo, hi, mid: (lo + hi) / 2, n: 0, wins: 0, _preds: [] })
}

for (const r of official) {
  const p = r.predicted?.win_prob_home
  const won = r.actual?.home_won
  if (p == null || won == null) continue
  const idx = Math.min(Math.floor(p / BUCKET_WIDTH), nBuckets - 1)
  buckets[idx].n++
  buckets[idx]._preds.push(p)
  if (won) buckets[idx].wins++
}

for (const b of buckets) {
  b.actual_rate = b.n > 0 ? +(b.wins / b.n).toFixed(4) : null
  b.avg_pred    = b.n > 0 ? +(b._preds.reduce((s, v) => s + v, 0) / b.n).toFixed(4) : null
  delete b._preds
}

const out = {
  season: SEASON,
  generated_at: new Date().toISOString(),
  total_games: official.length,
  by_run: byRun,
  bucket_width: BUCKET_WIDTH,
  buckets,
}

writeFileSync(outPath, JSON.stringify(out, null, 2))
console.log(`[calibration] wrote ${outPath} — ${official.length} official games, ${buckets.filter(b => b.n > 0).length} populated buckets`)
