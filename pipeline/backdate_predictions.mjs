#!/usr/bin/env node
/**
 * Backdate pregame prediction snapshots (#22 Option B, Dec 2 ask).
 *
 * One-time replay of what we WOULD have predicted for every completed
 * NBA game from Nov 20 onwards, using honest point-in-time inputs where
 * available. Writes the same JSONL shape as snapshot_predictions.mjs but
 * with `replayed: true` + `inputs_as_of` metadata so #21 calibration viz
 * can either include or exclude replayed data cleanly.
 *
 * Why Nov 20 is the floor: league_team_stats_history started Nov 19
 * (first daily snapshot). Rule — use the snapshot for `game_date - 1`
 * to guarantee the stats DON'T include the game we're replaying. So the
 * earliest game we can honestly backdate is Nov 20 (using Nov 19
 * snapshot). Games Oct 23 – Nov 19 require current stats = cheating,
 * so they're skipped.
 *
 * Inputs — honesty matrix (Kevin, Dec 2 night):
 *   ELO            — ✅ rebuilt game-by-game from games before game_date
 *   Team stats     — ✅ point-in-time from league_team_stats_history
 *   Player games   — ✅ filtered to games before game_date
 *   Injuries       — ⚠ nearest-prior injuries_history snapshot (only 4 exist:
 *                       Nov 19, 23, 30, Dec 1). Games between snapshots use
 *                       the latest earlier one. Flagged in inputs_as_of.
 *   Rosters        — ⚠ CURRENT rosters (no history exists). Early-season
 *                       trades/waivers are the leakage risk. Flagged.
 *
 * Idempotency: if a game's JSONL file already contains a line with
 * replayed:true for the same (game_id), SKIP — don't rewrite history
 * with slightly different numbers on each re-run.
 *
 * Usage:
 *   node pipeline/backdate_predictions.mjs           # process all eligible games
 *   node pipeline/backdate_predictions.mjs --dry-run # report counts only
 *
 * NOT wired into daily-refresh.sh — this is a one-time (or
 * occasional-rerun) manual tool, not a daily step.
 */
import { readFileSync, writeFileSync, appendFileSync, mkdirSync, existsSync, readdirSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { uniqueGames, runSeason } from '../app/src/lib/elo.js'
import { predictGame } from '../app/src/lib/predictions.js'
import { projectRoster, computeLeagueAverages } from '../app/src/lib/playerProjections.js'
import { isOnB2B } from '../app/src/lib/schedule.js'

const __dirname = dirname(fileURLToPath(import.meta.url))
const ROOT = join(__dirname, '..')
const SEASON = process.env.HAWKSTRACKER_SEASON || '2026-27'
const DRY_RUN = process.argv.includes('--dry-run')

// Earliest game date we can honestly backdate. Nov 19 is the earliest
// team-stats-history snapshot; using the "date - 1" rule for leakage
// safety means Nov 20 is our floor.
const BACKDATE_FLOOR = '2026-11-20'

// ─── Load the fixed-across-games inputs ──────────────────────────────
const statsHistoryDir = join(ROOT, `app/public/league_team_stats_history/${SEASON}`)
const injHistoryDir   = join(ROOT, `app/public/injuries_history/${SEASON}`)
const rostersPath     = join(ROOT, `app/public/team_rosters-${SEASON}.json`)
const gamesPath       = join(ROOT, `app/public/league_team_games-${SEASON}.json`)
const priorsPath      = join(ROOT, `app/public/player_priors-${SEASON}.json`)
const teamGameLogsDir = join(ROOT, 'app/public/team_game_logs')

const gamesByTeam = JSON.parse(readFileSync(gamesPath, 'utf8'))
const rosters     = JSON.parse(readFileSync(rostersPath, 'utf8'))
const priors      = existsSync(priorsPath) ? JSON.parse(readFileSync(priorsPath, 'utf8')) : null

const statsDates = readdirSync(statsHistoryDir).filter((f) => f.endsWith('.json'))
  .map((f) => f.replace('.json', '')).sort()
const injDates = existsSync(injHistoryDir)
  ? readdirSync(injHistoryDir).filter((f) => f.endsWith('.json'))
      .map((f) => f.replace('.json', '')).sort()
  : []

console.log(`[backdate] team stats snapshots: ${statsDates.length} (${statsDates[0]} → ${statsDates[statsDates.length - 1]})`)
console.log(`[backdate] injuries snapshots:   ${injDates.length}${injDates.length ? ' (' + injDates.join(', ') + ')' : ''}`)

// Normalize games for ELO (same shape uniqueGames expects)
const gamesForElo = {}
for (const [teamId, games] of Object.entries(gamesByTeam.games_by_team || {})) {
  gamesForElo[teamId] = games.map((g) => ({
    game_id: g.game_id, date: g.date, home_away: g.home_away, pts: g.pts,
  }))
}

// Per-team game logs cached across all games (lazy load)
const teamGameLogsCache = {}
function loadTeamGameLogs(teamId) {
  if (teamGameLogsCache[teamId] !== undefined) return teamGameLogsCache[teamId]
  const p = join(teamGameLogsDir, `${teamId}-${SEASON}.json`)
  teamGameLogsCache[teamId] = existsSync(p) ? JSON.parse(readFileSync(p, 'utf8')) : null
  return teamGameLogsCache[teamId]
}

const playerPriorsFor = priors
  ? (pid) => priors.players?.[String(pid)] || priors.league
  : null

// Nearest-prior-date helper: given a target date and a sorted list of
// dated snapshots, return the latest date <= target. Used for team stats
// (date - 1 to be safe) and for injuries (just nearest-prior).
function nearestPrior(target, dates) {
  let best = null
  for (const d of dates) {
    if (d <= target) best = d
    else break
  }
  return best
}

// Cache team stats JSON per date so we don't re-read the same file
const teamStatsCache = {}
function loadTeamStatsFor(date) {
  if (teamStatsCache[date]) return teamStatsCache[date]
  const p = join(statsHistoryDir, `${date}.json`)
  if (!existsSync(p)) return null
  const d = JSON.parse(readFileSync(p, 'utf8'))
  teamStatsCache[date] = d
  return d
}

// Cache injuries JSON per date
const injCache = {}
function loadInjForDate(date) {
  if (injCache[date] !== undefined) return injCache[date]
  const p = join(injHistoryDir, `${date}.json`)
  injCache[date] = existsSync(p) ? JSON.parse(readFileSync(p, 'utf8')) : null
  return injCache[date]
}

// ─── Walk every completed game, build the "unique game" list with ───
// ─── home/away sides + date, then filter to eligible backdate set ───
const allUnique = uniqueGames(gamesForElo)
const eligible = allUnique.filter((g) => g.date >= BACKDATE_FLOOR)
console.log(`[backdate] ${allUnique.length} total completed games; ${eligible.length} eligible for honest backdate (date >= ${BACKDATE_FLOOR})`)

if (DRY_RUN) {
  console.log('[backdate] --dry-run, exiting without writing')
  process.exit(0)
}

// ─── Per-game loop ────────────────────────────────────────────────────
const outDir = join(ROOT, `app/public/predictions_history/${SEASON}`)
mkdirSync(outDir, { recursive: true })

let written = 0, skippedExisting = 0, skippedMissing = 0
const nowIso = new Date().toISOString()

for (const g of eligible) {
  const outPath = join(outDir, `${g.game_id}.jsonl`)

  // Idempotency check — if a replayed:true line exists for this game,
  // leave it alone. We never re-run a backdate with slightly drifted
  // inputs on top of the one we already banked.
  if (existsSync(outPath)) {
    const existing = readFileSync(outPath, 'utf8')
    if (existing.split('\n').some((l) => l && JSON.parse(l).replayed === true)) {
      skippedExisting++
      continue
    }
  }

  // Compute the "inputs as of" dates:
  //   team stats: nearest snapshot <= (game_date - 1)
  //   injuries:   nearest snapshot <= game_date (same-day is OK — the
  //               morning cron snapshot predates evening tipoff)
  const prevDate = subtractOneDay(g.date)
  const statsAsOf = nearestPrior(prevDate, statsDates)
  const injAsOf   = nearestPrior(g.date, injDates)
  if (!statsAsOf) {
    skippedMissing++
    continue  // Shouldn't happen for games >= Nov 20 but defensive
  }

  const statsSnap = loadTeamStatsFor(statsAsOf)
  if (!statsSnap) { skippedMissing++; continue }
  const statsByTeamId = Object.fromEntries(statsSnap.teams.map((t) => [t.id, t]))
  const homeStats = statsByTeamId[g.home_id]
  const awayStats = statsByTeamId[g.away_id]
  if (!homeStats || !awayStats) { skippedMissing++; continue }

  // Rebuild ELO as of this game date: only include games played BEFORE
  // this date. This is the honest replay — the ELO we would have had
  // walking into this game, not the ELO we have now.
  const priorGames = allUnique.filter((pg) => pg.date < g.date)
  const eloRatings = runSeason(priorGames)
  const homeElo = eloRatings[g.home_id]
  const awayElo = eloRatings[g.away_id]
  // Teams making their season debut won't be in priorGames — fall back
  // to BASE_RATING (handled inside runSeason via the get() helper — any
  // team not in the dict gets 1505). OK to just read the result.
  if (homeElo == null || awayElo == null) { skippedMissing++; continue }

  // B2B flags: did either team play the day before? Honest check on
  // priorGames only (same filter — no leakage).
  const homePriorGames = gamesForElo[g.home_id]?.filter((pg) => pg.date < g.date) || []
  const awayPriorGames = gamesForElo[g.away_id]?.filter((pg) => pg.date < g.date) || []
  const homeOnB2B = isOnB2B(homePriorGames, g.date)
  const awayOnB2B = isOnB2B(awayPriorGames, g.date)

  const leagueAverages = computeLeagueAverages(statsSnap.teams)

  const base = predictGame({
    hawksElo: homeElo, oppElo: awayElo,
    hawksStats: homeStats, oppStats: awayStats,
    hawksAreHome: true,
    hawksOnB2B: homeOnB2B, oppOnB2B: awayOnB2B,
  })

  // Rosters — current (no history). Injuries — nearest prior snapshot.
  const homeRoster = rosters.teams?.[String(g.home_id)]
  const awayRoster = rosters.teams?.[String(g.away_id)]
  if (!homeRoster || !awayRoster) { skippedMissing++; continue }

  const injSnap = injAsOf ? loadInjForDate(injAsOf) : null
  const homeInjuries = injSnap?.by_team?.[String(g.home_id)] || {}
  const awayInjuries = injSnap?.by_team?.[String(g.away_id)] || {}

  // Player game logs filtered to pre-game dates — the rolling-form
  // features (EWMA, last-N averages) honestly exclude this game.
  const homeGameLogs = filterLogsBefore(loadTeamGameLogs(g.home_id), g.date)
  const awayGameLogs = filterLogsBefore(loadTeamGameLogs(g.away_id), g.date)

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

  // Same roster-sum override + spread-blended win prob as the live script
  let projHomePts = base.hawksPts, projAwayPts = base.oppPts
  const sumActive = (projs) => projs.reduce((s, p) => s + (p.dnp ? 0 : (p.pts || 0)), 0)
  if (homeProjs.length) { const s = sumActive(homeProjs); if (s) projHomePts = Math.round(s) }
  if (awayProjs.length) { const s = sumActive(awayProjs); if (s) projAwayPts = Math.round(s) }
  const spread = projAwayPts - projHomePts
  const spreadWinProbHome = normCdf(-spread / 12)
  const winProbHome = 0.5 * base.winProb + 0.5 * spreadWinProbHome

  const playerSnap = {}
  for (const projsArr of [homeProjs, awayProjs]) {
    for (const p of projsArr) {
      const pid = p.player?.id
      if (pid == null) continue
      playerSnap[pid] = {
        team_id: projsArr === homeProjs ? g.home_id : g.away_id,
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
    replayed: true,                  // KEY DISCRIMINATOR for #21 later
    inputs_as_of: {
      team_stats: statsAsOf,         // snapshot date used for team stats
      injuries:   injAsOf,           // snapshot date used for injuries (may be null if none ≤ game_date)
      rosters:    'current',         // we don't have historical rosters — leakage risk flagged
    },
    game_id: g.game_id,
    date: g.date,
    home_team_id: g.home_id,
    away_team_id: g.away_id,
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

  appendFileSync(outPath, JSON.stringify(snap) + '\n')
  written++
}

console.log(`[backdate] wrote ${written} replayed snapshot(s), skipped ${skippedExisting} already-backdated, ${skippedMissing} missing inputs`)

// ─── Helpers ─────────────────────────────────────────────────────────
function subtractOneDay(dateStr) {
  const d = new Date(dateStr + 'T12:00:00Z') // noon UTC — avoid TZ edge cases
  d.setUTCDate(d.getUTCDate() - 1)
  return d.toISOString().slice(0, 10)
}
function filterLogsBefore(teamGameLogs, cutoffDate) {
  if (!teamGameLogs) return null
  return {
    ...teamGameLogs,
    players: (teamGameLogs.players || []).map((p) => ({
      ...p,
      games: (p.games || []).filter((g) => g.date < cutoffDate),
    })),
  }
}
function round1(v) { return v == null ? null : Number(v.toFixed(1)) }
function round4(v) { return v == null ? null : Number(v.toFixed(4)) }
function normCdf(z) {
  const t = 1 / (1 + 0.2316419 * Math.abs(z))
  const d = 0.3989423 * Math.exp(-z * z / 2)
  const p = d * t * (0.3193815 + t * (-0.3565638 + t * (1.781478 + t * (-1.821256 + t * 1.330274))))
  return z > 0 ? 1 - p : p
}
