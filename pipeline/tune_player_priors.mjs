#!/usr/bin/env node
/**
 * Phase 9b — K-value tuner for per-stat padding.
 *
 * For each stat in STATS, sweeps K values and finds the one that minimizes
 * MAE on the Phase 7 league-wide backtest set. Stats are independent with
 * respect to K (the padding on PTS has no effect on REB MAE), so each is
 * optimized in isolation — this is 7 independent 1D optimizations, not a
 * 7D joint one.
 *
 * Computes "rate36 × everything-else" factorization per player-game so each
 * K candidate only re-evaluates the rate36 part (fast — maybe 1 ms per
 * player-game per K candidate).
 *
 * Run
 * ---
 *     node pipeline/tune_player_priors.mjs
 *
 * Prints the optimal K per stat + before/after MAE delta. Does NOT update
 * the STAT_PADDING constants in playerProjections.js — that's a manual
 * copy-paste after reviewing the tuner's output.
 */
import { readFileSync, existsSync, readdirSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { computeLeagueAverages } from '../app/src/lib/playerProjections.js'

const __dirname = dirname(fileURLToPath(import.meta.url))
const ROOT = join(__dirname, '..')
const SEASON = '2026-27'
const STATS = ['pts', 'reb', 'ast', 'fg3m', 'stl', 'blk', 'tov']

// Current K values — the ones in app/src/lib/playerProjections.js STAT_PADDING.
// Printed as "before" in the delta summary.
const CURRENT_K = { pts: 30, reb: 40, ast: 24, fg3m: 25, stl: 75, blk: 40, tov: 60 }

// The clamp + opp-adjustment constants replicated from playerProjections.js
// so this tuner doesn't have to import+monkey-patch projectPlayer. Keep in
// sync with the lib constants.
const STAT_ADJUSTMENTS = {
  pts:   { field: 'opp_pts',      side: 'offense' },
  reb:   { field: 'opp_reb',      side: 'offense' },
  ast:   { field: 'opp_ast',      side: 'offense' },
  fg3m:  { field: 'opp_fg3_pct',  side: 'offense' },
  tov:   { field: 'opp_tov',      side: 'offense' },
  stl:   { field: 'opp_tov',      side: 'defense' },
  blk:   { field: 'opp_fg_pct',   side: 'defense', invert: true },
}
const HCA_MULT = 0.014

function clamp(x, lo = 0.75, hi = 1.25) {
  if (!isFinite(x) || x <= 0) return 1
  return Math.max(lo, Math.min(hi, x))
}

// Phase 8 EWMA MIN — replicated so the tuner's projected MIN matches the
// live model exactly.
const MIN_EWMA_BETA = 0.5 ** (1 / 2)
function ewmaMinutes(games, beta = MIN_EWMA_BETA) {
  const played = games.filter((g) => g.min > 0)
  if (!played.length) return 0
  const newestFirst = played.slice().reverse()
  let num = 0, den = 0
  for (let i = 0; i < newestFirst.length; i++) {
    const w = Math.pow(beta, i)
    num += newestFirst[i].min * w
    den += w
  }
  return num / den
}

// ─── Load inputs ─────────────────────────────────────────────────────
const log26 = JSON.parse(readFileSync(join(ROOT, `data/backtest/league_player_game_logs-${SEASON}.json`), 'utf8'))
const curStats = JSON.parse(readFileSync(join(ROOT, `app/public/league_team_stats-${SEASON}.json`), 'utf8'))
const priorsFile = JSON.parse(readFileSync(join(ROOT, `app/public/player_priors-${SEASON}.json`), 'utf8'))
const leaguePrior = priorsFile.league
const playerPriorMap = new Map(
  Object.entries(priorsFile.players).map(([pid, p]) => [Number(pid), p])
)
function priorsFor(pid) { return playerPriorMap.get(pid) || leaguePrior }

const HD = join(ROOT, `app/public/league_team_stats_history/${SEASON}`)
let snapDates = []
if (existsSync(HD)) snapDates = readdirSync(HD).filter(f => /^\d{4}-\d{2}-\d{2}\.json$/.test(f)).map(f => f.replace('.json','')).sort()
const snapCache = {}
function statsAsOf(d) { let p=null; for (const x of snapDates) if (x < d) p=x; else break; if (!p) return null
  if (!snapCache[p]) snapCache[p] = JSON.parse(readFileSync(join(HD, `${p}.json`), 'utf8'))
  return snapCache[p] }

// ─── Index chronologically ─────────────────────────────────────────────
const rowsByPlayer = new Map()
const rowsByTeam = new Map()
for (const r of log26.rows) {
  if (!rowsByPlayer.has(r.player_id)) rowsByPlayer.set(r.player_id, [])
  rowsByPlayer.get(r.player_id).push(r)
  if (!rowsByTeam.has(r.team_id)) rowsByTeam.set(r.team_id, new Map())
  const tg = rowsByTeam.get(r.team_id)
  if (!tg.has(r.game_id)) tg.set(r.game_id, { date: r.date, home: r.home, opp: r.opp, rows: [] })
  tg.get(r.game_id).rows.push(r)
}
const tById = (ts, id) => ts.teams.find((t) => t.id === id)
const tByTri = (ts, tri) => ts.teams.find((t) => t.tricode === tri)

// ─── Precompute per-game factorization ────────────────────────────────
// For each player-game we score: compute `multiplier` such that
//   projected[stat] = padded_rate36(stat, K) × multiplier[stat]
// then MAE_stat = |projected - actual| averaged over the sample.
//
// multiplier[stat] = projectedMin/36 × paceAdj × oppMult × hcaMult(stat)
//
// Factorization lets a K sweep evaluate billions of (K candidate × player-
// game) combos in seconds since rate36 math is O(1) per combo.
const samples = []  // each: { prior[], totals[], opps, mult[], actual[] }
let nSkipPrior = 0, nSkipDnp = 0
for (const [teamId, tg] of rowsByTeam) {
  const chrono = [...tg.entries()].sort((a, b) => a[1].date.localeCompare(b[1].date))
  for (const [gameId, g] of chrono) {
    const ts = statsAsOf(g.date) || curStats
    const team = tById(ts, teamId), opp = tByTri(ts, g.opp)
    if (!team || !opp) continue
    const leagueAverages = computeLeagueAverages(ts.teams)
    const projectedPace = (team.pace + opp.pace) / 2
    const paceAdj = projectedPace / team.pace

    for (const actual of g.rows) {
      const prior = (rowsByPlayer.get(actual.player_id) || []).filter(r => r.date < g.date)
      if (!prior.length) { nSkipPrior++; continue }
      if (!actual.min) { nSkipDnp++; continue }

      const projMin = ewmaMinutes(prior)
      if (!projMin) continue
      const priors = priorsFor(actual.player_id)

      const sample = { prior: {}, totals: {}, opps: 0, mult: {}, actual: {} }
      // Per-stat totals (events + min) over prior played games
      const played = prior.filter(r => r.min > 0)
      const totalMin = played.reduce((a, r) => a + r.min, 0)
      sample.opps = totalMin / 36
      for (const s of STATS) {
        sample.totals[s] = played.reduce((a, r) => a + (r[s] || 0), 0)
        sample.prior[s]  = priors[s] ?? leaguePrior[s] ?? 0
        sample.actual[s] = actual[s] ?? 0

        // Per-stat multiplier (everything except the padded rate36 term)
        let oppMult = 1
        const adj = STAT_ADJUSTMENTS[s]
        if (adj && opp[adj.field] != null && leagueAverages[adj.field]) {
          let ratio = opp[adj.field] / leagueAverages[adj.field]
          if (adj.invert) ratio = 1 / ratio
          oppMult = clamp(ratio)
        }
        let hca = 1
        if ((s === 'pts' || s === 'fg3m')) {
          hca = g.home ? 1 + HCA_MULT : 1 - HCA_MULT
        }
        sample.mult[s] = (projMin / 36) * paceAdj * oppMult * hca
      }
      samples.push(sample)
    }
  }
}
console.log(`[tune] loaded ${samples.length} samples (skipped ${nSkipPrior} no-prior, ${nSkipDnp} DNP)`)

// ─── Sweep K per stat ─────────────────────────────────────────────────
function maeForK(stat, K) {
  let sum = 0
  for (const s of samples) {
    const padded = (s.totals[stat] + K * s.prior[stat]) / (s.opps + K)
    const projected = padded * s.mult[stat]
    sum += Math.abs(projected - s.actual[stat])
  }
  return sum / samples.length
}

function sweep(stat) {
  // Coarse first, then zoom in
  const candidates = [0, 1, 2, 3, 5, 8, 12, 16, 20, 25, 30, 40, 50, 65, 80, 100, 125, 150, 200, 300, 500]
  let bestK = null, bestMae = Infinity
  for (const K of candidates) {
    const m = maeForK(stat, K)
    if (m < bestMae) { bestMae = m; bestK = K }
  }
  // Fine zoom ± around bestK
  const zoom = []
  for (let k = Math.max(0, bestK - 10); k <= bestK + 10; k += 0.5) zoom.push(k)
  for (const K of zoom) {
    const m = maeForK(stat, K)
    if (m < bestMae) { bestMae = m; bestK = K }
  }
  return { K: bestK, mae: bestMae }
}

console.log('\nTuning K per stat...\n')
console.log(`stat   current_K  current_MAE   best_K  best_MAE    Δ`)
console.log('─'.repeat(60))
const results = {}
for (const stat of STATS) {
  const currentMae = maeForK(stat, CURRENT_K[stat])
  const { K, mae } = sweep(stat)
  results[stat] = { current: CURRENT_K[stat], best: K, currentMae, bestMae: mae }
  const delta = (mae - currentMae).toFixed(3)
  console.log(`${stat.padEnd(6)} ${String(CURRENT_K[stat]).padStart(6)}     ${currentMae.toFixed(3)}        ${String(K).padStart(5)}     ${mae.toFixed(3)}      ${delta}`)
}

console.log('\nRecommended STAT_PADDING (paste into playerProjections.js):')
console.log('const STAT_PADDING = {')
for (const stat of STATS) {
  console.log(`  ${stat.padEnd(5)} ${Math.round(results[stat].best)},`)
}
console.log('}')
