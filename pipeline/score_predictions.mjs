#!/usr/bin/env node
/**
 * score_predictions — #22 Phase 4.
 *
 * Joins pregame prediction snapshots (written by snapshot_predictions.mjs
 * in Phase 2 + the pretipoff poller in Phase 3) to the actual box scores
 * on R2, and emits app/public/scored_predictions-<SEASON>.jsonl —
 * one line per (game_id, snapshot_ts) pair.
 *
 * That file is the input the D&T-style per-game results view and the #21
 * reliability-diagram logic both read. It's the "what did we say vs what
 * actually happened" ledger.
 *
 * Usage:
 *   node pipeline/score_predictions.mjs                # incremental: score only new combos
 *   node pipeline/score_predictions.mjs --backfill     # score everything from scratch
 *   node pipeline/score_predictions.mjs --season 2025-26
 *
 * Wires into scripts/daily-refresh.sh after fetch_boxscores.
 *
 * Idempotency: before scoring a snapshot, check the existing output for a
 * line with the same (game_id, ts). Skip if present. --backfill clears the
 * output first so everything is re-scored (one-time or when the output
 * shape changes).
 *
 * Output line shape:
 *   {
 *     game_id, date, snapshot_ts, run,     // identity + which snapshot
 *     replayed, inputs_as_of,               // honesty metadata (Phase 2 backdate)
 *     home_team_id, away_team_id, home_tricode, away_tricode,
 *     actual: {
 *       home_pts, away_pts, margin,         // margin = home - away (neg = away won)
 *       total, home_won                     // derived
 *     },
 *     predicted: {                          // echo of snapshot.team_level
 *       win_prob_home, proj_home_pts, proj_away_pts, spread, total
 *     },
 *     deltas: {
 *       margin_miss,                        // abs(actual.margin - predicted.margin)
 *       total_miss,                         // abs(actual.total - predicted.total)
 *       home_pts_miss, away_pts_miss,
 *       favorite_correct                    // did win_prob_home>0.5 match home_won?
 *     },
 *     players: [                            // per-player predicted-vs-actual
 *       {
 *         player_id, team_id, name,
 *         pred: {min, pts, reb, ast, stl, blk, fg3m, tov},
 *         actual: {min, pts, reb, ast, stl, blk, fg3m, tov} | null,  // null = DNP/didn't play
 *         deltas: {min, pts, reb, ast, stl, blk, fg3m, tov} | null,  // null if actual null
 *         dnp_predicted, dnp_actual
 *       }, ...
 *     ]
 *   }
 */
import { readFileSync, writeFileSync, appendFileSync, mkdirSync, existsSync, readdirSync, truncateSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = dirname(fileURLToPath(import.meta.url))
const ROOT = join(__dirname, '..')

// ─── CLI ─────────────────────────────────────────────────────────────
const args = process.argv.slice(2)
let backfill = false
let seasonArg = null
for (let i = 0; i < args.length; i++) {
  if (args[i] === '--backfill') backfill = true
  else if (args[i] === '--season' && args[i + 1]) { seasonArg = args[i + 1]; i++ }
}
const SEASON = seasonArg || process.env.HAWKSTRACKER_SEASON || '2026-27'

const snapshotDir = join(ROOT, `app/public/predictions_history/${SEASON}`)
const outPath = join(ROOT, `app/public/scored_predictions-${SEASON}.jsonl`)
const R2_BASE = 'https://pub-1576a7e81e164bd5bf0379f1754125c8.r2.dev/boxscores'

if (!existsSync(snapshotDir)) {
  console.error(`[score] no snapshots dir at ${snapshotDir}`)
  process.exit(0)
}

// ─── Idempotency: load existing (game_id, ts) pairs so we skip them ──
const seen = new Set() // "game_id|ts"
if (backfill) {
  if (existsSync(outPath)) { truncateSync(outPath, 0); console.log(`[score] --backfill: cleared ${outPath}`) }
} else if (existsSync(outPath)) {
  const lines = readFileSync(outPath, 'utf8').trim().split('\n').filter(Boolean)
  for (const l of lines) {
    try { const r = JSON.parse(l); seen.add(`${r.game_id}|${r.snapshot_ts}`) } catch {}
  }
  console.log(`[score] ${seen.size} snapshots already scored`)
}

// ─── Per-run box score cache so a game with 3 snapshots only fetches once ─
const boxCache = new Map() // game_id → parsed box score OR null OR 'missing'
async function getBox(gameId) {
  if (boxCache.has(gameId)) return boxCache.get(gameId)
  try {
    const r = await fetch(`${R2_BASE}/${gameId}.json`)
    if (r.status === 404 || r.status === 403) { boxCache.set(gameId, 'missing'); return 'missing' }
    if (!r.ok) { console.error(`[score] HTTP ${r.status} for ${gameId}`); boxCache.set(gameId, null); return null }
    const j = await r.json()
    const parsed = parseBox(j)
    boxCache.set(gameId, parsed)
    return parsed
  } catch (e) {
    console.error(`[score] fetch error for ${gameId}: ${e.message}`)
    boxCache.set(gameId, null)
    return null
  }
}

// ─── Parse the NBA.com box score shape into our normalized form ──────
function parseBox(raw) {
  const rs = raw.resultSets || []
  const playerRs = rs.find((r) => r.name === 'PlayerStats')
  const teamRs = rs.find((r) => r.name === 'TeamStats')
  if (!playerRs || !teamRs) return null
  const asDicts = (rs) => rs.rowSet.map((row) => Object.fromEntries(rs.headers.map((h, i) => [h, row[i]])))
  const players = asDicts(playerRs).map((p) => ({
    player_id: p.PLAYER_ID, team_id: p.TEAM_ID, name: p.PLAYER_NAME,
    dnp: !p.MIN || p.COMMENT?.toLowerCase().includes('dnp') || p.COMMENT?.toLowerCase().includes('inactive'),
    stats: {
      min: parseMin(p.MIN), pts: p.PTS ?? 0, reb: p.REB ?? 0, ast: p.AST ?? 0,
      stl: p.STL ?? 0, blk: p.BLK ?? 0, fg3m: p.FG3M ?? 0, tov: p.TO ?? 0,
    },
  }))
  const teams = asDicts(teamRs)
  return { players, teams }
}

// "31:33" → 31.55; "31" → 31; null/"" → 0
function parseMin(m) {
  if (!m) return 0
  const s = String(m)
  if (s.includes(':')) {
    const [mm, ss] = s.split(':').map(Number)
    return +(mm + (ss || 0) / 60).toFixed(2)
  }
  return Number(s) || 0
}

// ─── Score one snapshot line ─────────────────────────────────────────
async function scoreSnapshot(snap) {
  const key = `${snap.game_id}|${snap.ts}`
  if (seen.has(key)) return { skipped: 'already-scored' }

  const box = await getBox(snap.game_id)
  if (box === 'missing') return { skipped: 'box-not-yet-available' }
  if (!box) return { skipped: 'box-fetch-failed' }

  const homeTeam = box.teams.find((t) => t.TEAM_ID === snap.home_team_id)
  const awayTeam = box.teams.find((t) => t.TEAM_ID === snap.away_team_id)
  if (!homeTeam || !awayTeam) return { skipped: 'teams-not-in-box' }
  const actualHome = homeTeam.PTS, actualAway = awayTeam.PTS
  const actualMargin = actualHome - actualAway
  const actualTotal = actualHome + actualAway
  const homeWon = actualHome > actualAway
  const predMargin = -snap.team_level.spread  // snapshot spread is home POV neg = home favored
  const predTotal = snap.team_level.total
  const favoriteCorrect = (snap.team_level.win_prob_home > 0.5) === homeWon

  // Per-player join: snapshot.players is keyed by pid; box.players is a list
  const boxByPid = Object.fromEntries(box.players.map((p) => [String(p.player_id), p]))
  const playerRows = []
  for (const [pid, projPlayer] of Object.entries(snap.players)) {
    const bp = boxByPid[pid]
    const pred = projPlayer.proj
    const actual = bp ? bp.stats : null
    // Per-stat delta. When a predicted stat is null (we marked the player
    // DNP at prediction time), we compute a null delta for that stat
    // rather than treating null as 0 — otherwise a predicted-DNP who
    // actually played would record a delta from zero, not from our
    // (nonexistent) prediction. Keeps per-stat aggregate MAE honest.
    const dstat = (a, p) => (p == null ? null : +(a - p).toFixed(2))
    const deltas = actual ? {
      min:  dstat(actual.min,  pred.min),
      pts:  dstat(actual.pts,  pred.pts),
      reb:  dstat(actual.reb,  pred.reb),
      ast:  dstat(actual.ast,  pred.ast),
      stl:  dstat(actual.stl,  pred.stl),
      blk:  dstat(actual.blk,  pred.blk),
      fg3m: dstat(actual.fg3m, pred.fg3m),
      tov:  dstat(actual.tov,  pred.tov),
    } : null
    playerRows.push({
      player_id: Number(pid), team_id: projPlayer.team_id, name: projPlayer.name,
      pred, actual, deltas,
      dnp_predicted: !!projPlayer.dnp,
      dnp_actual: bp ? bp.dnp : true, // not in box = didn't play
    })
  }

  const row = {
    game_id: snap.game_id, date: snap.date,
    snapshot_ts: snap.ts, run: snap.run || null,
    replayed: snap.replayed || false,
    inputs_as_of: snap.inputs_as_of || null,
    home_team_id: snap.home_team_id, away_team_id: snap.away_team_id,
    home_tricode: snap.home_tricode, away_tricode: snap.away_tricode,
    actual: {
      home_pts: actualHome, away_pts: actualAway,
      margin: actualMargin, total: actualTotal, home_won: homeWon,
    },
    predicted: {
      win_prob_home: snap.team_level.win_prob_home,
      proj_home_pts: snap.team_level.proj_home_pts,
      proj_away_pts: snap.team_level.proj_away_pts,
      spread: snap.team_level.spread,
      total: snap.team_level.total,
    },
    deltas: {
      margin_miss: Math.abs(actualMargin - predMargin),
      total_miss: Math.abs(actualTotal - predTotal),
      home_pts_miss: Math.abs(actualHome - snap.team_level.proj_home_pts),
      away_pts_miss: Math.abs(actualAway - snap.team_level.proj_away_pts),
      favorite_correct: favoriteCorrect,
    },
    players: playerRows,
  }
  appendFileSync(outPath, JSON.stringify(row) + '\n')
  seen.add(key)
  return { scored: true }
}

// ─── Main: walk every .jsonl in the snapshots dir ────────────────────
const files = readdirSync(snapshotDir).filter((f) => f.endsWith('.jsonl'))
console.log(`[score] ${files.length} snapshot files in ${snapshotDir} (${SEASON})`)

let scored = 0, skipAlready = 0, skipMissing = 0, skipFail = 0, errored = 0
for (const f of files) {
  const lines = readFileSync(join(snapshotDir, f), 'utf8').trim().split('\n').filter(Boolean)
  for (const l of lines) {
    let snap
    try { snap = JSON.parse(l) } catch { errored++; continue }
    const r = await scoreSnapshot(snap)
    if (r.scored) scored++
    else if (r.skipped === 'already-scored') skipAlready++
    else if (r.skipped === 'box-not-yet-available') skipMissing++
    else { skipFail++ }
  }
}
console.log(`[score] scored=${scored} already=${skipAlready} not-yet-played=${skipMissing} failed=${skipFail} parse-errors=${errored}`)
