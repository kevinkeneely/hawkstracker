#!/usr/bin/env node
/**
 * Timestamped pregame prediction snapshots (#22 of post-launch-followups).
 *
 * Every time this script runs — twice a day via scripts/daily-refresh.sh
 * (2 AM + 12:30 PM ET) — it:
 *
 *   1. Finds every NBA game scheduled today or tomorrow that hasn't
 *      started yet (status_code === 1).
 *   2. For each one, runs the SAME team-prediction + roster-projection
 *      logic the frontend uses (imported from app/src/lib/predictions.js
 *      and playerProjections.js — single source of truth, no duplication).
 *   3. Appends one JSON line per game to
 *      app/public/predictions_history/<season>/<game_id>.jsonl.
 *
 * Why: #21 (calibration tracking) needs to compare "what we predicted at
 * a given moment" against "what actually happened" — and the only honest
 * way to do that is to freeze the prediction at that moment, not
 * re-derive it later (re-derivation is a backtest, which is useful but a
 * different thing — EPM calls this the "live record vs replay" split).
 *
 * File shape (JSONL = one JSON object per line, append-only — never
 * read-modify-written, so no lock contention):
 *
 *   {
 *     "ts": "2026-12-02T07:00:00Z",   // when this snapshot was taken (UTC)
 *     "run": "am" | "pm",             // which of the two daily cron slots
 *     "game_id": "0022600123",
 *     "date": "2026-12-03",            // game date (not snapshot date)
 *     "home_team_id": 1610612737,
 *     "away_team_id": 1610612748,
 *     "home_tricode": "ATL",
 *     "away_tricode": "MIA",
 *     "team_level": {
 *       "win_prob_home": 0.58,         // what we predicted home team wins
 *       "proj_home_pts": 116,
 *       "proj_away_pts": 112,
 *       "spread": -4.0,                 // from home POV (neg = home favored)
 *       "total": 228,
 *       "home_elo": 1657,
 *       "away_elo": 1610
 *     },
 *     "players": {                     // per-player projections — enables
 *                                      // per-stat calibration later (#21
 *                                      // scope is win%, but we'd regret
 *                                      // not banking player projections)
 *       "1630700": {                   // player_id as key
 *         "team_id": 1610612737, "name": "Dyson Daniels",
 *         "proj": {"min": 32, "pts": 11, "reb": 6, "ast": 5,
 *                  "stl": 3, "blk": 0.5, "fg3m": 1.5, "tov": 2},
 *         "dnp": false, "injury_status": null
 *       }, …
 *     }
 *   }
 *
 * Only games where we have both teams' rosters + game logs get
 * snapshotted. Missing data → skip silently (logged to stderr).
 *
 * Scope decision (Kevin, Dec 2 night):
 * - LEAGUE-WIDE (all 30 teams, ~15 games/night), not Hawks-only. The #32
 *   work made team-generic projectRoster possible. Hawks-only would mean
 *   ~82 games/season across sparse win-% buckets; league-wide means
 *   ~1,230 — enough to be statistically meaningful by late December.
 * - TODAY + TOMORROW (not just today) so we capture AM→PM deltas on
 *   games that are 24h+ out, in case an injury report lands between runs.
 */
import { readFileSync, writeFileSync, appendFileSync, mkdirSync, existsSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { uniqueGames, runSeason } from '../app/src/lib/elo.js'
import { predictGame } from '../app/src/lib/predictions.js'
import { projectRoster, computeLeagueAverages } from '../app/src/lib/playerProjections.js'
import { isOnB2B } from '../app/src/lib/schedule.js'

const __dirname = dirname(fileURLToPath(import.meta.url))
const ROOT = join(__dirname, '..')
const SEASON = process.env.HAWKSTRACKER_SEASON || '2026-27'

// ─── Which run (am/pm) are we in? ────────────────────────────────────
// The 2 AM cron sets COWBOY_SNAPSHOT_RUN=am, the 12:30 PM cron sets pm.
// Fallback: infer from local hour. Not critical — just a label for
// distinguishing "pre-injury-report morning" from "post-injury-report
// afternoon" snapshots in the JSONL stream later.
// ─── CLI args (Phase 3, Dec 7): --game-id <id> --kind <am|pm|pre_tipoff> ──
// When --game-id is passed, snapshot ONLY that one game (used by the
// pretipoff poller). When --kind is passed, use that as the `run` label.
// If both omitted, existing today+tomorrow batch behavior with run label
// from env var or hour-of-day fallback.
const args = process.argv.slice(2)
let cliGameId = null
let cliKind = null
for (let i = 0; i < args.length; i++) {
  if (args[i] === '--game-id' && args[i + 1]) { cliGameId = args[i + 1]; i++ }
  else if (args[i] === '--kind' && args[i + 1]) { cliKind = args[i + 1]; i++ }
}

const now = new Date()
const runLabel = cliKind
  || process.env.HAWKSTRACKER_SNAPSHOT_RUN
  || (now.getHours() < 11 ? 'am' : 'pm')

// ─── Inputs we need ──────────────────────────────────────────────────
// All already produced by earlier daily-refresh steps — this script
// runs AFTER them (see scripts/daily-refresh.sh wiring).
const schedPath = join(ROOT, `app/public/league_schedule-${SEASON}.json`)
const statsPath = join(ROOT, `app/public/league_team_stats-${SEASON}.json`)
const gamesPath = join(ROOT, `app/public/league_team_games-${SEASON}.json`)
const rostersPath = join(ROOT, `app/public/team_rosters-${SEASON}.json`)
const injPath = join(ROOT, `app/public/injuries-${SEASON}.json`)
const priorsPath = join(ROOT, `app/public/player_priors-${SEASON}.json`)
const teamGameLogsDir = join(ROOT, 'app/public/team_game_logs')

for (const p of [schedPath, statsPath, gamesPath, rostersPath]) {
  if (!existsSync(p)) {
    console.error(`[snapshot] ERROR: missing required input ${p}`)
    process.exit(1)
  }
}

const schedule = JSON.parse(readFileSync(schedPath, 'utf8'))
const stats = JSON.parse(readFileSync(statsPath, 'utf8'))
const gamesByTeam = JSON.parse(readFileSync(gamesPath, 'utf8'))
const rosters = JSON.parse(readFileSync(rostersPath, 'utf8'))
const injuries = existsSync(injPath) ? JSON.parse(readFileSync(injPath, 'utf8')) : { by_team: {} }
const priors = existsSync(priorsPath) ? JSON.parse(readFileSync(priorsPath, 'utf8')) : null

// league_team_games is keyed by team_id → array of games. Normalize to
// the shape uniqueGames() expects (strip to home_away, pts, date, game_id).
const gamesForElo = {}
for (const [teamId, games] of Object.entries(gamesByTeam.games_by_team || {})) {
  gamesForElo[teamId] = games.map((g) => ({
    game_id: g.game_id,
    date: g.date,
    home_away: g.home_away,
    pts: g.pts,
  }))
}

// ─── Compute league-wide ELO (one-time; identical to RollingPowerRating) ──
const finalEloRatings = runSeason(uniqueGames(gamesForElo))
const leagueAverages = computeLeagueAverages(stats.teams)
const statsByTeamId = Object.fromEntries(stats.teams.map((t) => [t.id, t]))

// ─── Per-team game logs are lazy-loaded (one file per team) ──────────
const teamGameLogsCache = {}
function loadTeamGameLogs(teamId) {
  if (teamGameLogsCache[teamId] !== undefined) return teamGameLogsCache[teamId]
  const p = join(teamGameLogsDir, `${teamId}-${SEASON}.json`)
  if (!existsSync(p)) { teamGameLogsCache[teamId] = null; return null }
  const d = JSON.parse(readFileSync(p, 'utf8'))
  teamGameLogsCache[teamId] = d
  return d
}

// player_priors lookup helper — mirrors the frontend's playerPriorsFor
const playerPriorsFor = priors
  ? (pid) => priors.players?.[String(pid)] || priors.league
  : null

// ─── Find upcoming games: today + tomorrow, not yet started ──────────
function dateStr(d) {
  // YYYY-MM-DD in ET so it matches the schedule file's date strings
  // (NBA.com schedule uses ET game dates — a late West Coast game still
  // dates to the East Coast calendar date it tipped off on).
  const et = new Date(d.toLocaleString('en-US', { timeZone: 'America/New_York' }))
  return `${et.getFullYear()}-${String(et.getMonth() + 1).padStart(2, '0')}-${String(et.getDate()).padStart(2, '0')}`
}
const todayStr = dateStr(now)
const tomorrow = new Date(now.getTime() + 24 * 60 * 60 * 1000)
const tomorrowStr = dateStr(tomorrow)
const targetDates = new Set([todayStr, tomorrowStr])

// Walk schedules_by_team to find unique upcoming games. Each game
// appears under both teams' schedules — dedupe on game_id.
const upcoming = new Map() // game_id → { game_id, date, home_team_id, away_team_id }
for (const [teamIdStr, teamSched] of Object.entries(schedule.schedules_by_team || {})) {
  const teamId = Number(teamIdStr)
  for (const g of teamSched.games || []) {
    if (cliGameId) {
      if (g.game_id !== cliGameId) continue
    } else {
      if (!targetDates.has(g.date)) continue
      if (g.status_code !== 1) continue // 1 = scheduled (not yet started/completed)
    }
    const existing = upcoming.get(g.game_id)
    if (existing) {
      // Fill in the other side
      if (g.home_away === 'home') existing.home_team_id = teamId
      else existing.away_team_id = teamId
    } else {
      upcoming.set(g.game_id, {
        game_id: g.game_id,
        date: g.date,
        home_team_id: g.home_away === 'home' ? teamId : null,
        away_team_id: g.home_away === 'away' ? teamId : null,
      })
    }
  }
}

// Drop games missing a side (shouldn't happen but defensive)
const games = [...upcoming.values()].filter((g) => g.home_team_id && g.away_team_id)
if (cliGameId) {
  console.log(`[snapshot] single-game mode for ${cliGameId}: ${games.length} match(es) found (run: ${runLabel})`)
} else {
  console.log(`[snapshot] ${games.length} upcoming games on ${todayStr} / ${tomorrowStr} (run: ${runLabel})`)
}

// ─── Build + write one snapshot per game ─────────────────────────────
const outDir = join(ROOT, `app/public/predictions_history/${SEASON}`)
mkdirSync(outDir, { recursive: true })

let written = 0, skipped = 0
const nowIso = now.toISOString()

for (const g of games) {
  const homeStats = statsByTeamId[g.home_team_id]
  const awayStats = statsByTeamId[g.away_team_id]
  const homeElo = finalEloRatings[g.home_team_id]
  const awayElo = finalEloRatings[g.away_team_id]
  const homeRoster = rosters.teams?.[String(g.home_team_id)]
  const awayRoster = rosters.teams?.[String(g.away_team_id)]
  if (!homeStats || !awayStats || homeElo == null || awayElo == null
      || !homeRoster || !awayRoster) {
    console.error(`[snapshot] skip game ${g.game_id}: missing stats/elo/roster`)
    skipped++
    continue
  }

  // Team-level base prediction (ELO-based win prob + projected pts).
  // predictGame uses hawks*/opp* param names historically — pass home as
  // "hawks" slot so returned winProb is the home team's.
  const homeOnB2B = isOnB2B(gamesForElo[g.home_team_id], g.date)
  const awayOnB2B = isOnB2B(gamesForElo[g.away_team_id], g.date)
  const base = predictGame({
    hawksElo: homeElo, oppElo: awayElo,
    hawksStats: homeStats, oppStats: awayStats,
    hawksAreHome: true,
    hawksOnB2B: homeOnB2B, oppOnB2B: awayOnB2B,
  })

  // Per-player projections for both rosters.
  const homeGameLogs = loadTeamGameLogs(g.home_team_id)
  const awayGameLogs = loadTeamGameLogs(g.away_team_id)
  const homeInjuries = injuries.by_team?.[String(g.home_team_id)] || {}
  const awayInjuries = injuries.by_team?.[String(g.away_team_id)] || {}

  function rosterProject(teamRoster, teamStats, oppStatsIn, teamIsHome, teamOnB2B, teamInjuries, teamGameLogs) {
    if (!teamGameLogs) return []
    const players = (teamRoster.players || []).map((p) => ({ id: p.player_id, name: p.name, pos: p.position }))
    const gamesByPid = Object.fromEntries((teamGameLogs.players || []).map((p) => [p.id, p.games]))
    const { projections } = projectRoster({
      players, gamesByPid,
      team: teamStats, oppTeam: oppStatsIn,
      leagueAverages, injuries: teamInjuries,
      teamIsHome, teamOnB2B, playerPriorsFor,
    })
    return projections
  }
  const homeProjs = rosterProject(homeRoster, homeStats, awayStats, true,  homeOnB2B, homeInjuries, homeGameLogs)
  const awayProjs = rosterProject(awayRoster, awayStats, homeStats, false, awayOnB2B, awayInjuries, awayGameLogs)

  // Roster-sum override of team scores + spread-blended win prob — mirrors
  // UpcomingGamePrediction.jsx line ~245-253 exactly. If a roster-sum
  // isn't available (missing game logs) we fall back to the base.
  let projHomePts = base.hawksPts, projAwayPts = base.oppPts
  const sumActive = (projs) => projs.reduce((s, p) => s + (p.dnp ? 0 : (p.pts || 0)), 0)
  if (homeProjs.length) {
    const s = sumActive(homeProjs); if (s) projHomePts = Math.round(s)
  }
  if (awayProjs.length) {
    const s = sumActive(awayProjs); if (s) projAwayPts = Math.round(s)
  }
  const spread = projAwayPts - projHomePts // home POV: neg = home favored
  // Spread → win prob via the EXACT normCdf approximation the frontend
  // uses (UpcomingGamePrediction.jsx line 314). Inlined here because
  // it isn't exported anywhere.
  const spreadWinProbHome = normCdf(-spread / 12)
  const winProbHome = 0.5 * base.winProb + 0.5 * spreadWinProbHome

  // Assemble per-player projection subset. Keep it tight — enough to
  // calibrate per-stat later without ballooning snapshot size. Excludes
  // the uncertainty bands (those are deterministic from projected MIN +
  // the Phase 7 backtest, so we can re-derive them later).
  // projectRoster returns {...proj, player: {id, name, pos}} per entry —
  // the top-level has projected stats + flags (dnp, injuryStatus), the
  // nested player object has identity. Earlier version read p.id (undef'd).
  const playerSnap = {}
  for (const projsArr of [homeProjs, awayProjs]) {
    for (const p of projsArr) {
      const pid = p.player?.id
      if (pid == null) continue
      playerSnap[pid] = {
        team_id: projsArr === homeProjs ? g.home_team_id : g.away_team_id,
        name: p.player.name,
        proj: {
          min: round1(p.min), pts: round1(p.pts), reb: round1(p.reb),
          ast: round1(p.ast), stl: round1(p.stl), blk: round1(p.blk),
          fg3m: round1(p.fg3m), tov: round1(p.tov),
        },
        dnp: !!p.dnp,
        injury_status: p.injuryStatus || null,
      }
    }
  }

  const snap = {
    ts: nowIso,
    run: runLabel,
    game_id: g.game_id,
    date: g.date,
    home_team_id: g.home_team_id,
    away_team_id: g.away_team_id,
    home_tricode: homeRoster.tricode,
    away_tricode: awayRoster.tricode,
    team_level: {
      win_prob_home: round4(winProbHome),
      proj_home_pts: projHomePts,
      proj_away_pts: projAwayPts,
      spread: Number(spread.toFixed(1)),
      total: projHomePts + projAwayPts,
      home_elo: Math.round(homeElo),
      away_elo: Math.round(awayElo),
    },
    players: playerSnap,
  }

  // Pre-tipoff idempotency: the poller fires every 10 min, so a successful
  // snapshot shouldn't be re-taken on the next poll within the same tip
  // window. Skip if a pre_tipoff snapshot for this game was written in the
  // last 15 min.
  const outPath = join(outDir, `${g.game_id}.jsonl`)
  if (runLabel === 'pre_tipoff' && existsSync(outPath)) {
    const existing = readFileSync(outPath, 'utf8').trim().split('\n')
      .map((l) => { try { return JSON.parse(l) } catch { return null } })
      .filter(Boolean)
    const lastPre = existing.filter((s) => s.run === 'pre_tipoff')
      .sort((a, b) => b.ts.localeCompare(a.ts))[0]
    if (lastPre && (now - new Date(lastPre.ts)) < 15 * 60 * 1000) {
      console.log(`[snapshot] skip pre_tipoff for ${g.game_id}: last one at ${lastPre.ts}`)
      skipped++
      continue
    }
  }

  appendFileSync(outPath, JSON.stringify(snap) + '\n')
  written++
}

console.log(`[snapshot] wrote ${written} snapshot(s), skipped ${skipped}`)

// ─── Small formatting helpers ────────────────────────────────────────
function round1(v) { return v == null ? null : Number(v.toFixed(1)) }
function round4(v) { return v == null ? null : Number(v.toFixed(4)) }

// Standard normal CDF — Abramowitz & Stegun approximation. EXACT copy
// of the inline helper in UpcomingGamePrediction.jsx line 314 so spread-
// derived win probabilities are identical between the live frontend and
// this snapshot script.
function normCdf(z) {
  const t = 1 / (1 + 0.2316419 * Math.abs(z))
  const d = 0.3989423 * Math.exp(-z * z / 2)
  const p = d * t * (0.3193815 + t * (-0.3565638 + t * (1.781478 + t * (-1.821256 + t * 1.330274))))
  return z > 0 ? 1 - p : p
}
