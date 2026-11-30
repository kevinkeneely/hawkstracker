#!/usr/bin/env node
/**
 * League-wide player-projection backtest (Phase 7 of 6b).
 *
 * Replays four models against every completed 2026-27 NBA player-game to
 * produce honest, baseline-relative MAE numbers. Supersedes the Hawks-
 * only Phase 5 backtest (which measured ±5.1 PTS MAE over 165 player-
 * games — the research pass flagged that sample as ~135× too small to
 * distinguish a real improvement from noise).
 *
 * Models scored
 *   current: current projection (Phases 1, 2, 4, 5 — Phase 3 teammate-
 *            out usage redistribution skipped league-wide because we
 *            don't have league-wide injury history)
 *   b1:      season-to-date per-game average of the player's prior games
 *   b2:      last-10-game per-game average
 *   b3:      prior-season per-game average (2025-26 → 2026-27 only)
 *
 * Inputs
 *   data/backtest/league_player_game_logs-2026-27.json  (walk target)
 *   data/backtest/league_player_game_logs-2025-26.json  (prior season for b3)
 *   app/public/league_team_stats-2026-27.json           (current team stats
 *                                                        — fallback for pre-
 *                                                        snapshot games)
 *   app/public/league_team_stats_history/2026-27/*.json (point-in-time stats)
 *
 * Output
 *   app/public/projection_backtest-2026-27.json
 *     - Keeps backward-compat fields (`mae`, `sample_count_per_stat`, `notes`)
 *       so UpcomingGamePlayerProjections.jsx's existing load still works.
 *     - Extends with `per_model` (current + b1/b2/b3) and `buckets` (MAE
 *       broken out by projected MIN: fringe <15, rotation 15-27, starter 28+).
 *
 * Leakage: every rolling feature uses only games with date < the game being
 * scored. One-off assertion: for any scored player-game, `prior.length ===
 * priorCount <= season_game_index - 1`.
 */
import { readFileSync, writeFileSync, readdirSync, existsSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  projectPlayer, computeLeagueAverages,
} from '../app/src/lib/playerProjections.js'

const __dirname = dirname(fileURLToPath(import.meta.url))
const ROOT = join(__dirname, '..')
const SEASON = '2026-27'
const PRIOR_SEASON = '2025-26'
const STATS = ['min', 'pts', 'reb', 'ast', 'fg3m', 'stl', 'blk', 'tov']

// ─── Load inputs ─────────────────────────────────────────────────────
const log26 = JSON.parse(readFileSync(
  join(ROOT, `data/backtest/league_player_game_logs-${SEASON}.json`), 'utf8'))
const log25 = existsSync(join(ROOT, `data/backtest/league_player_game_logs-${PRIOR_SEASON}.json`))
  ? JSON.parse(readFileSync(
      join(ROOT, `data/backtest/league_player_game_logs-${PRIOR_SEASON}.json`), 'utf8'))
  : { rows: [] }

const curStats = JSON.parse(readFileSync(
  join(ROOT, `app/public/league_team_stats-${SEASON}.json`), 'utf8'))

// Point-in-time snapshots (Nov 18, 2026 onward) — same mechanism as the
// Hawks-only backtest.
const HISTORY_DIR = join(ROOT, `app/public/league_team_stats_history/${SEASON}`)
let snapshotDates = []
if (existsSync(HISTORY_DIR)) {
  snapshotDates = readdirSync(HISTORY_DIR)
    .filter((f) => /^\d{4}-\d{2}-\d{2}\.json$/.test(f))
    .map((f) => f.replace('.json', ''))
    .sort()
}
const snapshotCache = {}
function statsAsOf(dateIso) {
  let pick = null
  for (const d of snapshotDates) {
    if (d < dateIso) pick = d
    else break
  }
  if (!pick) return null
  if (!snapshotCache[pick]) {
    snapshotCache[pick] = JSON.parse(
      readFileSync(join(HISTORY_DIR, `${pick}.json`), 'utf8'))
  }
  return snapshotCache[pick]
}

// ─── Index inputs ─────────────────────────────────────────────────────
// 2026-27 rows sorted chronologically by the transform. Build per-player
// and per-team chronological views.
const rowsByPlayer = new Map()   // player_id → [rows] chrono
const rowsByTeam   = new Map()   // team_id → Map(game_id → {date, home, opp_tricode, rows})
for (const r of log26.rows) {
  if (!rowsByPlayer.has(r.player_id)) rowsByPlayer.set(r.player_id, [])
  rowsByPlayer.get(r.player_id).push(r)
  if (!rowsByTeam.has(r.team_id)) rowsByTeam.set(r.team_id, new Map())
  const tg = rowsByTeam.get(r.team_id)
  if (!tg.has(r.game_id)) tg.set(r.game_id, { date: r.date, home: r.home, opp: r.opp, rows: [] })
  tg.get(r.game_id).rows.push(r)
}

// Phase 9: per-player per-36 priors loaded from the public file written by
// pipeline/transform_player_priors.py. Same source of truth as the frontend
// so backtest MAE reflects the exact priors the live site uses.
const priorsFile = JSON.parse(readFileSync(
  join(ROOT, `app/public/player_priors-${SEASON}.json`), 'utf8'))
const leaguePrior = priorsFile.league
const playerPriorMap = new Map(
  Object.entries(priorsFile.players).map(([pid, p]) => [Number(pid), p])
)
function priorsFor(pid) { return playerPriorMap.get(pid) || leaguePrior }
console.log(`[backtest] loaded ${playerPriorMap.size} per-player priors from ${priorsFile.prior_season}`)
console.log(`[backtest] league fallback per-36:`, leaguePrior)

// Prior-season per-game averages (for baseline b3). Just one average per
// player across all 2025-26 games they played in.
const priorSeasonAvg = new Map()  // player_id → {stat: avg}
{
  const bucket = new Map()
  for (const r of log25.rows) {
    if (!bucket.has(r.player_id)) bucket.set(r.player_id, [])
    bucket.get(r.player_id).push(r)
  }
  for (const [pid, rows] of bucket) {
    const played = rows.filter((r) => r.min > 0)
    if (!played.length) continue
    const avg = {}
    for (const s of STATS) {
      avg[s] = played.reduce((a, r) => a + (r[s] || 0), 0) / played.length
    }
    priorSeasonAvg.set(pid, avg)
  }
}

// Team lookup helpers (by id / tricode).
function teamById(stats, id) { return stats.teams.find((t) => t.id === id) }
function teamByTri(stats, tri) { return stats.teams.find((t) => t.tricode === tri) }

// ─── B2B helper (per team) ────────────────────────────────────────────
// Walk each team's chrono game list once to flag which dates follow a game
// the calendar day before. Cached to avoid repeated scans.
const b2bByTeamDate = new Map()  // `${teamId}:${date}` → bool
for (const [teamId, tg] of rowsByTeam) {
  const dates = [...tg.values()].map((g) => g.date).sort()
  for (let i = 0; i < dates.length; i++) {
    const today = dates[i]
    const yesterday = new Date(Date.parse(today + 'T00:00:00Z') - 86400000)
      .toISOString().slice(0, 10)
    b2bByTeamDate.set(`${teamId}:${today}`, dates.includes(yesterday))
  }
}

// ─── Baselines ────────────────────────────────────────────────────────
function perGameAvg(games) {
  if (!games.length) return null
  const played = games.filter((g) => g.min > 0)
  if (!played.length) return null
  const out = {}
  for (const s of STATS) {
    out[s] = played.reduce((a, g) => a + (g[s] || 0), 0) / played.length
  }
  return out
}

function baselineSTD(prior) { return perGameAvg(prior) }         // season-to-date
function baselineL10(prior) { return perGameAvg(prior.slice(-10)) }
function baselinePriorSeason(player_id) { return priorSeasonAvg.get(player_id) || null }

// ─── Current-model projection (thin wrapper around projectPlayer) ─────
// Phase 3 teammate-out redistribution is skipped league-wide (no injury
// history for 29 non-Hawks teams), so this measures Phases 1, 2, 4 of
// the current model only.
function projectCurrent({ player, playerGames, teamStats, teamId, oppTricode, gameDate, home }) {
  const team = teamById(teamStats, teamId)
  const opp  = teamByTri(teamStats, oppTricode)
  if (!team || !opp) return null
  const leagueAverages = computeLeagueAverages(teamStats.teams)
  const b2b = !!b2bByTeamDate.get(`${teamId}:${gameDate}`)
  // Phase 8d: approximate expected spread from team net ratings + HCA so the
  // blowout trim has something to fire on. Not ELO-based (keeps the backtest
  // dependency-free of the ELO pipeline), but net-rating differential is a
  // perfectly good proxy for "is this team favored by a lot?"
  const hca = home ? 2.5 : -2.5
  const expectedSpread = (team.net_rating ?? 0) - (opp.net_rating ?? 0) + hca
  return projectPlayer({
    player,
    playerGames,
    team,                     // #32 Session 2: lib is now team-generic
    oppTeam: opp,
    leagueAverages,
    injury: null,
    teamIsHome: home,
    teamOnB2B: b2b,
    expectedSpread,
    playerPriors: priorsFor(player.id),
  })
}

// ─── Accumulators ─────────────────────────────────────────────────────
const MODELS = ['current', 'b1_std', 'b2_l10', 'b3_prior']
const BUCKETS = ['fringe', 'rotation', 'starter', 'all']

// errors[model][bucket][stat] = [signed residual (actual - proj) values]
const errors = {}
for (const m of MODELS) {
  errors[m] = {}
  for (const b of BUCKETS) {
    errors[m][b] = {}
    for (const s of STATS) errors[m][b][s] = []
  }
}

// Session 2 (#32 Nov 30): per-team accumulator for the Hawks-vs-rest parity
// gate. errorsByTeam[model][team_id][stat] = [signed residual] — populated by
// record() in parallel with the bucket accumulator. Only the 'current' model
// needs per-team tracking for the gate, but we build for all models for
// symmetry (cheap — array pushes).
const HAWKS_TEAM_ID = '1610612737'
const errorsByTeam = {}
for (const m of MODELS) errorsByTeam[m] = {}

function bucketFor(projMin) {
  if (projMin == null) return null
  if (projMin < 15) return 'fringe'
  if (projMin < 28) return 'rotation'
  return 'starter'
}

function record(model, bucket, stat, projVal, actualVal, teamId) {
  if (projVal == null || actualVal == null) return
  // Signed residual: positive = actual exceeded projection; negative = projection
  // was too high. MAE still derived as mean(|e|), but keeping the sign lets us
  // compute asymmetric p10 / p90 quantile bands (#25 v2 Nov 30).
  const err = actualVal - projVal
  errors[model][bucket][stat].push(err)
  errors[model]['all'][stat].push(err)
  // Session 2: also record per-team for the Hawks-vs-rest parity check (#32 Step C).
  const tid = String(teamId)
  if (!errorsByTeam[model][tid]) {
    errorsByTeam[model][tid] = {}
    for (const s of STATS) errorsByTeam[model][tid][s] = []
  }
  errorsByTeam[model][tid][stat].push(err)
}

// ─── Walk ─────────────────────────────────────────────────────────────
let nPlayerGames = 0
let nSkippedNoPrior = 0
let nSkippedDnp = 0
let nFellBackToCurrent = 0

for (const [teamId, tg] of rowsByTeam) {
  const chronoGames = [...tg.entries()]  // [game_id, {date, home, opp, rows}]
    .sort((a, b) => a[1].date.localeCompare(b[1].date))

  for (const [gameId, g] of chronoGames) {
    // Team-level opponent stats (point-in-time, with fallback).
    let teamStats = statsAsOf(g.date)
    if (!teamStats) { teamStats = curStats; nFellBackToCurrent++ }

    for (const actual of g.rows) {
      const pid = actual.player_id
      const allPlayerGames = rowsByPlayer.get(pid) || []
      const prior = allPlayerGames.filter((r) => r.date < g.date)
      if (prior.length === 0) { nSkippedNoPrior++; continue }

      // DNP (0 MIN actual) — excluded by design, matches Phase 5 behavior.
      if (!actual.min || actual.min === 0) { nSkippedDnp++; continue }

      nPlayerGames++

      // Current-model projection
      const cur = projectCurrent({
        player: { id: pid, name: actual.player_name, pos: '' },
        playerGames: prior,
        teamStats,
        teamId,
        oppTricode: g.opp,
        gameDate: g.date,
        home: g.home,
      })
      // Baselines
      const b1 = baselineSTD(prior)
      const b2 = baselineL10(prior)
      const b3 = baselinePriorSeason(pid)

      const b = bucketFor(cur?.min) || 'rotation'

      for (const s of STATS) {
        record('current',  b, s, cur?.[s],  actual[s], teamId)
        record('b1_std',   b, s, b1?.[s],   actual[s], teamId)
        record('b2_l10',   b, s, b2?.[s],   actual[s], teamId)
        record('b3_prior', b, s, b3?.[s],   actual[s], teamId)
      }
    }
  }
}

// ─── Aggregate ────────────────────────────────────────────────────────
// Standard "nearest-rank" quantile: returns the kth-percentile value of a
// sorted array. Returns null on empty. Used for p10 / p90 residual bands.
function quantile(sortedAsc, pct) {
  if (!sortedAsc.length) return null
  const idx = Math.min(sortedAsc.length - 1, Math.max(0, Math.round((pct / 100) * (sortedAsc.length - 1))))
  return sortedAsc[idx]
}

function statTable(errs) {
  const mae = {}
  const p10 = {}
  const p90 = {}
  const n   = {}
  for (const s of STATS) {
    const vals = errs[s]
    n[s] = vals.length
    if (!vals.length) { mae[s] = null; p10[s] = null; p90[s] = null; continue }
    // MAE = mean of |signed residual|
    mae[s] = Number((vals.reduce((a, v) => a + Math.abs(v), 0) / vals.length).toFixed(2))
    const sorted = [...vals].sort((a, b) => a - b)
    p10[s] = Number(quantile(sorted, 10).toFixed(2))
    p90[s] = Number(quantile(sorted, 90).toFixed(2))
  }
  return { mae, p10, p90, n }
}

const per_model = {}
for (const m of MODELS) {
  per_model[m] = {
    all:      statTable(errors[m].all),
    fringe:   statTable(errors[m].fringe),
    rotation: statTable(errors[m].rotation),
    starter:  statTable(errors[m].starter),
  }
}

// Session 2 (#32 Step C): per-team MAE for the Hawks-vs-rest parity gate.
// For each model + team_id, compute MAE (mean of |residual|) + sample count
// per stat. Then compute per-stat Hawks vs rest-of-league mean-MAE comparison.
function _meanAbs(arr) {
  if (!arr.length) return null
  return Number((arr.reduce((a, v) => a + Math.abs(v), 0) / arr.length).toFixed(3))
}
function _teamMaeTable(statArrays) {
  const t = { mae: {}, n: {} }
  for (const s of STATS) {
    t.mae[s] = _meanAbs(statArrays[s])
    t.n[s]   = statArrays[s].length
  }
  return t
}

const per_team_mae = {}
for (const m of MODELS) {
  per_team_mae[m] = {}
  for (const [tid, statArrays] of Object.entries(errorsByTeam[m])) {
    per_team_mae[m][tid] = _teamMaeTable(statArrays)
  }
}

// Hawks-vs-rest comparison for the current model. For each stat:
//   hawks_mae         = MAE on Hawks player-games
//   rest_mae          = mean of (per-team MAE) across the other 29 teams
//   delta_pct         = (rest_mae - hawks_mae) / hawks_mae * 100
//   parity_gate_pass  = |delta_pct| <= 15 (i.e. within 15%)
const hawks_data = per_team_mae.current[HAWKS_TEAM_ID]
const other_team_maes = Object.entries(per_team_mae.current)
  .filter(([tid]) => tid !== HAWKS_TEAM_ID)
  .map(([, data]) => data.mae)

const hawks_vs_rest = { per_stat: {}, gate_pass: true, gate_failed_stats: [] }
for (const s of STATS) {
  const hawks_mae = hawks_data?.mae?.[s] ?? null
  const otherVals = other_team_maes.map((m) => m[s]).filter((v) => v != null)
  const rest_mae = otherVals.length
    ? Number((otherVals.reduce((a, v) => a + v, 0) / otherVals.length).toFixed(3))
    : null
  let delta_pct = null
  let within_15pct = null
  if (hawks_mae != null && rest_mae != null && hawks_mae > 0) {
    delta_pct = Number(((rest_mae - hawks_mae) / hawks_mae * 100).toFixed(1))
    within_15pct = Math.abs(delta_pct) <= 15
    if (!within_15pct) {
      hawks_vs_rest.gate_pass = false
      hawks_vs_rest.gate_failed_stats.push(s)
    }
  }
  hawks_vs_rest.per_stat[s] = {
    hawks_mae,
    rest_mae,
    delta_pct,
    within_15pct,
    hawks_n: hawks_data?.n?.[s] ?? 0,
    rest_n_teams: otherVals.length,
  }
}

// Backward-compat: top-level `mae` and `sample_count_per_stat` mirror the
// current-model, all-buckets numbers so existing frontend code still works.
const compat = per_model.current.all

const notes = []
if (nFellBackToCurrent > 0) {
  notes.push(
    `${nFellBackToCurrent} games used current league_team_stats (no point-` +
    `in-time snapshot available; snapshotting started ${snapshotDates[0] || '(none yet)'})`
  )
}
notes.push(`${nSkippedDnp} player-games excluded (DNP / 0 MIN actual)`)
notes.push(`${nSkippedNoPrior} player-games excluded (no prior games — rookies / mid-season signings on game 1)`)
notes.push(`Phase 3 (teammate-out usage redistribution) skipped league-wide ` +
           `— no injury history for non-Hawks teams. Current-model scores ` +
           `measure Phases 1, 2, 4.`)

// Unique game ids scored — one physical NBA game shows up in both teams'
// chronological lists, so count distinct game_ids rather than team-game
// iterations for the "n_games" front-end back-compat field.
const nGames = new Set()
for (const [, tg] of rowsByTeam) for (const gid of tg.keys()) nGames.add(gid)

const out = {
  season: SEASON,
  generated_at: new Date().toISOString(),
  n_games: nGames.size,
  n_player_games: nPlayerGames,
  n_excluded_dnp: nSkippedDnp,
  n_excluded_no_prior_games: nSkippedNoPrior,
  // Back-compat
  mae: compat.mae,
  sample_count_per_stat: compat.n,
  // New in Phase 7
  per_model,
  // New in #32 Session 2 (Nov 30): per-team split + Hawks-vs-rest gate
  per_team_mae,
  hawks_vs_rest,
  models: {
    current:  'Current model (Phases 1, 2, 4) — league-wide',
    b1_std:   'Baseline 1: season-to-date per-game average',
    b2_l10:   'Baseline 2: last-10 per-game average',
    b3_prior: 'Baseline 3: prior-season per-game average (players with 2025-26 games only)',
  },
  buckets: {
    fringe:   'projected MIN < 15',
    rotation: 'projected MIN 15-27',
    starter:  'projected MIN >= 28',
  },
  notes,
}

const outPath = join(ROOT, `app/public/projection_backtest-${SEASON}.json`)
writeFileSync(outPath, JSON.stringify(out, null, 2))

console.log(`[backtest] wrote ${outPath}`)
console.log(`[backtest] ${nPlayerGames} player-games scored league-wide`)
console.log(`[backtest] MAE (current, all buckets):`, compat.mae)
console.log(`[backtest] model comparison (PTS MAE):`)
for (const m of MODELS) {
  const v = per_model[m].all.mae.pts
  console.log(`  ${m.padEnd(10)}  ${v != null ? v.toFixed(2) : '—'}  (n=${per_model[m].all.n.pts})`)
}

console.log('')
console.log('[backtest] === #32 Session 2 Hawks-vs-rest parity gate ===')
console.log(`  Model: current. Hawks (n=${hawks_data?.n?.pts ?? 0}) vs ${hawks_vs_rest.per_stat.pts?.rest_n_teams ?? 0} other teams.`)
for (const s of STATS) {
  const d = hawks_vs_rest.per_stat[s]
  if (d.hawks_mae == null || d.rest_mae == null) {
    console.log(`  ${s.padEnd(4)}  (insufficient data)`)
    continue
  }
  const dirMark = d.within_15pct ? 'OK ' : '!! '
  const sign = d.delta_pct > 0 ? '+' : ''
  console.log(`  ${s.padEnd(4)}  Hawks MAE ${d.hawks_mae.toFixed(2)}  |  Rest MAE ${d.rest_mae.toFixed(2)}  |  Δ ${sign}${d.delta_pct.toFixed(1)}%  ${dirMark}`)
}
console.log('')
if (hawks_vs_rest.gate_pass) {
  console.log('[backtest] ✅ GATE PASS — opp-side projections within 15% of Hawks on all stats')
  console.log('[backtest] Session 2 complete, ready for Session 3 (opp UI)')
} else {
  console.log('[backtest] ⚠ GATE FAIL — stats outside 15% parity: ' + hawks_vs_rest.gate_failed_stats.join(', '))
  console.log('[backtest] Investigate before Session 3; check per_team_mae in the output JSON')
}
