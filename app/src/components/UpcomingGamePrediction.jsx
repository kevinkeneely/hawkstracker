import { useEffect, useMemo, useState } from 'react'
import { uniqueGames, runSeason, carryOver, ratingHistoryByDate } from '../lib/elo'
import { predictGame } from '../lib/predictions'
import { CalibrationCallout } from './CalibrationDiagram'
import { projectRoster, computeLeagueAverages } from '../lib/playerProjections'
import { isOnB2B } from '../lib/schedule'
import { HAWKS_TEAM_ID, TRICODE_TO_TEAM_ID, TEAM_ID_TO_TRICODE } from '../lib/teamIds'

const CURRENT_SEASON = '2026-27'
const PRIOR_SEASON   = '2025-26'

/**
 * UpcomingGamePrediction — team-level projection for a scheduled game.
 *
 * Generalized Dec 1 2026 (was Hawks-only; now accepts any `teamId`).
 * Default remains HAWKS_TEAM_ID so existing call sites on the Hawks
 * homepage + Hawks BoxScorePage keep working unchanged. Other TeamHomePage
 * instances pass their own teamId.
 *
 * Data sources differ by whose team is "team":
 *   Hawks (teamId === HAWKS_TEAM_ID):
 *     - roster:    /hawksData-<SEASON>.json  →  .players (rich 135-key per-player)
 *     - game logs: /game_logs-<SEASON>.json  →  .players[].games
 *   Other (teamId !== HAWKS_TEAM_ID):
 *     - roster:    /team_rosters-<SEASON>.json  →  .teams[teamId].players
 *                  (bare {player_id, name, position} shape)
 *     - game logs: /team_game_logs/<teamId>-<SEASON>.json  →  .players[].games
 * Same split that UpcomingGamePlayerProjections uses (Session 3 pattern).
 *
 * Renders four tiles (win prob, projected score, implied spread, implied
 * total) with a short disclosure line clarifying this is our ELO-based
 * projection, not a sportsbook line.
 *
 * Score override:
 * Both scores (team + opp) are overridden with sum-of-per-player-projections
 * (injury aware) when the data is available. The win-prob tile stays
 * internally consistent via a 50/50 blend of the ELO-derived prob and a
 * spread-derived prob (Normal CDF, σ=12).
 */
export default function UpcomingGamePrediction({
  teamId = HAWKS_TEAM_ID,
  oppTricode,
  teamIsHome,
  gameDate,
  // Back-compat: old call sites used `hawksAreHome`. If passed and teamIsHome
  // is undefined, treat it as the team-is-home flag.
  hawksAreHome,
}) {
  const isHawks = teamId === HAWKS_TEAM_ID
  const resolvedTeamIsHome = teamIsHome !== undefined ? teamIsHome : hawksAreHome
  const teamTricode = TEAM_ID_TO_TRICODE[teamId] || 'ATL'

  const [games25, setGames25] = useState(null)
  const [games26, setGames26] = useState(null)
  const [stats,   setStats]   = useState(null)
  const [error,   setError]   = useState(null)

  // Team roster + game logs — two paths depending on whether this is the Hawks.
  const [teamData,     setTeamData]     = useState(null)  // Hawks path: hawksData
  const [teamGameLogs, setTeamGameLogs] = useState(null)  // Hawks path: game_logs
  const [teamRosters,  setTeamRosters]  = useState(null)  // All-teams roster file (both opp + non-Hawks team)
  const [oppGameLogs,  setOppGameLogs]  = useState(null)  // Opp team's per-player games
  const [nonHawksTeamGameLogs, setNonHawksTeamGameLogs] = useState(null)  // Per-team file for the team when NOT Hawks
  const [injuries,     setInjuries]     = useState(null)
  const [priors,       setPriors]       = useState(null)

  // Resolve oppTeamId synchronously from the static map so the opp-side
  // fetches can happen in the same Promise.all as everything else.
  const oppTeamId = TRICODE_TO_TEAM_ID[oppTricode]

  useEffect(() => {
    let cancelled = false
    const sharedFetches = [
      fetch(`/league_team_games-${PRIOR_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/league_team_games-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/league_team_stats-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/injuries-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/player_priors-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/team_rosters-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
    ]
    // Hawks: load the rich hawksData + game_logs (existing files).
    // Other teams: team data comes from team_rosters[teamId] and per-team game_logs.
    const teamDataFetch = isHawks
      ? fetch(`/hawksData-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null))
      : Promise.resolve(null)
    const teamGameLogsFetch = isHawks
      ? fetch(`/game_logs-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null))
      : Promise.resolve(null)
    const nonHawksTeamLogsFetch = !isHawks && teamId
      ? fetch(`/team_game_logs/${teamId}-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null))
      : Promise.resolve(null)
    const oppLogsFetch = oppTeamId
      ? fetch(`/team_game_logs/${oppTeamId}-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null))
      : Promise.resolve(null)

    Promise.all([
      ...sharedFetches,
      teamDataFetch,
      teamGameLogsFetch,
      nonHawksTeamLogsFetch,
      oppLogsFetch,
    ])
      .then(([g25, g26, s, inj, pr, tr, h, gl, ntgl, ogl]) => {
        if (cancelled) return
        setGames25(g25?.games_by_team || null)
        setGames26(g26?.games_by_team || null)
        setStats(s || null)
        setInjuries(inj || null)
        setPriors(pr)
        setTeamRosters(tr)
        setTeamData(h)
        setTeamGameLogs(gl)
        setNonHawksTeamGameLogs(ntgl)
        setOppGameLogs(ogl)
      })
      .catch((e) => { if (!cancelled) setError(e.message) })
    return () => { cancelled = true }
  }, [isHawks, teamId, oppTeamId])

  const prediction = useMemo(() => {
    if (!games25 || !games26 || !stats) return null
    // Same chain as Rolling Power Rating so the two views stay consistent:
    // prior season full run -> 75% carryover -> walk current season.
    const final25 = runSeason(uniqueGames(games25), {})
    const start26 = carryOver(final25)
    const { finalRatings } = ratingHistoryByDate(uniqueGames(games26), start26)

    const teamElo  = finalRatings[teamId]
    const oppTeam  = stats.teams.find((t) => t.tricode === oppTricode)
    if (!oppTeam || teamElo == null) return null
    const oppElo   = finalRatings[oppTeam.id]
    const teamStats = stats.teams.find((t) => t.id === teamId)
    if (oppElo == null || !teamStats) return null

    // Phase 4 (Nov 20): check B2B for both teams.
    const teamOnB2B = gameDate ? isOnB2B(games26[teamId],     gameDate) : false
    const oppOnB2B  = gameDate ? isOnB2B(games26[oppTeam.id], gameDate) : false

    // predictGame() still uses hawks*/opp* param names internally — pass
    // teamStats/teamElo/teamOnB2B into the hawks* slots. The function
    // is perspective-agnostic; the naming is historical.
    const basePrediction = predictGame({
      hawksElo:    teamElo,
      oppElo,
      hawksStats:  teamStats,
      oppStats:    oppTeam,
      hawksAreHome: resolvedTeamIsHome,
      hawksOnB2B:  teamOnB2B,
      oppOnB2B,
    })

    // Shared helpers for the two roster-sum overrides below.
    const leagueAverages = computeLeagueAverages(stats.teams)
    const playerPriorsFor = priors
      ? (pid) => priors.players?.[String(pid)] || priors.league
      : null
    const teamInjuries = injuries?.by_team?.[String(teamId)] || (isHawks ? injuries?.players : null) || {}
    const oppInjuries  = oppTeam ? (injuries?.by_team?.[String(oppTeam.id)] || {}) : {}

    // ─── Team score override ───
    // Override team score with sum of per-player projections when we have
    // everything needed. Keeps the team card internally consistent with
    // the per-player table on the same page — critical for the injury-aware
    // case where team-level ORtg doesn't know about out players but
    // projectRoster does.
    let teamPts = basePrediction.hawksPts  // predictGame returns in hawks*/opp* keys
    if (isHawks && teamData && teamGameLogs) {
      // Hawks path: rich player data from hawksData
      const gamesByPid = Object.fromEntries(
        (teamGameLogs.players || []).map((p) => [p.id, p.games])
      )
      const { projections: teamProj } = projectRoster({
        players: teamData.players,
        gamesByPid,
        team: teamStats,
        oppTeam,
        leagueAverages,
        injuries: teamInjuries,
        teamIsHome: resolvedTeamIsHome,
        teamOnB2B,
        playerPriorsFor,
      })
      const rosterTeamPts = teamProj.reduce(
        (s, p) => s + (p.dnp ? 0 : (p.pts || 0)),
        0,
      )
      if (rosterTeamPts) teamPts = Math.round(rosterTeamPts)
    } else if (!isHawks && teamRosters?.teams?.[String(teamId)] && nonHawksTeamGameLogs) {
      // Other team path: bare roster from team_rosters + per-team game logs
      const teamRoster = teamRosters.teams[String(teamId)]
      const teamPlayers = (teamRoster.players || []).map((p) => ({
        id: p.player_id,
        name: p.name,
        pos: p.position,
      }))
      const gamesByPid = Object.fromEntries(
        (nonHawksTeamGameLogs.players || []).map((p) => [p.id, p.games])
      )
      const { projections: teamProj } = projectRoster({
        players: teamPlayers,
        gamesByPid,
        team: teamStats,
        oppTeam,
        leagueAverages,
        injuries: teamInjuries,
        teamIsHome: resolvedTeamIsHome,
        teamOnB2B,
        playerPriorsFor,
      })
      const rosterTeamPts = teamProj.reduce(
        (s, p) => s + (p.dnp ? 0 : (p.pts || 0)),
        0,
      )
      if (rosterTeamPts) teamPts = Math.round(rosterTeamPts)
    }

    // ─── Opp score override ───
    // Mirror of the team override. Opp data always comes from team_rosters
    // + team_game_logs (per-team files), regardless of whether team is the Hawks.
    let oppPts = basePrediction.oppPts
    const oppRoster = oppTeamId && teamRosters?.teams?.[String(oppTeamId)]
    if (oppRoster && oppGameLogs) {
      const oppPlayers = (oppRoster.players || []).map((p) => ({
        id: p.player_id,
        name: p.name,
        pos: p.position,
      }))
      const oppGamesByPid = Object.fromEntries(
        (oppGameLogs.players || []).map((p) => [p.id, p.games])
      )
      const { projections: oppProjPlayers } = projectRoster({
        players: oppPlayers,
        gamesByPid: oppGamesByPid,
        team: oppTeam,
        oppTeam: teamStats,
        leagueAverages,
        injuries: oppInjuries,
        teamIsHome: !resolvedTeamIsHome,
        teamOnB2B: oppOnB2B,
        playerPriorsFor,
      })
      const rosterOppPts = oppProjPlayers.reduce(
        (s, p) => s + (p.dnp ? 0 : (p.pts || 0)),
        0,
      )
      if (rosterOppPts) oppPts = Math.round(rosterOppPts)
    }

    const spread = oppPts - teamPts  // Team POV: negative = team favored

    // Nov 30: blend ELO-based win-prob with a spread-derived win-prob so the
    // win-prob tile stays internally consistent with the projected score.
    const spreadWinProb = normCdf(-spread / 12)
    const winProb = 0.5 * basePrediction.winProb + 0.5 * spreadWinProb

    return {
      ...basePrediction,
      teamPts,
      oppPts,
      spread,
      total: teamPts + oppPts,
      winProb,
    }
  }, [games25, games26, stats, oppTricode, oppTeamId, teamId, isHawks,
      resolvedTeamIsHome, gameDate,
      teamData, teamGameLogs, teamRosters, nonHawksTeamGameLogs, oppGameLogs,
      injuries, priors])

  // Silent on error / missing data — prediction block is optional context.
  if (error || !prediction) return null

  const { winProb, teamPts, oppPts, spread, total } = prediction
  const teamFavored = spread < 0
  // Spread display: always from this team's POV. Negative = team favored.
  const spreadLabel = teamFavored
    ? `${teamTricode} ${spread.toFixed(1)}`
    : `${teamTricode} +${Math.abs(spread).toFixed(1)}`

  return (
    <section className="ugp-section" aria-label="Game prediction">
      <h3 className="ugp-title">Game projection</h3>
      <div className="ugp-tiles">
        <div className="ugp-tile">
          <div className="ugp-tile-label">{teamTricode} win prob</div>
          <div className="ugp-tile-value">{Math.round(winProb * 100)}%</div>
        </div>
        <div className="ugp-tile">
          <div className="ugp-tile-label">Projected score</div>
          <div className="ugp-tile-value">
            {resolvedTeamIsHome
              ? `${teamTricode} ${teamPts} - ${oppTricode} ${oppPts}`
              : `${oppTricode} ${oppPts} - ${teamTricode} ${teamPts}`}
          </div>
        </div>
        <div className="ugp-tile">
          <div className="ugp-tile-label">Spread</div>
          <div className="ugp-tile-value">{spreadLabel}</div>
        </div>
        <div className="ugp-tile">
          <div className="ugp-tile-label">Total</div>
          <div className="ugp-tile-value">O/U {total}</div>
        </div>
      </div>
      <p className="ugp-note">
        From our ELO + pace-adjusted team ratings + per-player projections.
        Not a betting line.
      </p>
      {/* #21 callout — game-specific honesty line sourced from the
          season's reliability data. Returns null when the confidence
          level has fewer than MIN_SAMPLES games of history behind it. */}
      <CalibrationCallout
        season={CURRENT_SEASON}
        predictedWinProbHome={resolvedTeamIsHome ? winProb : 1 - winProb}
      />
    </section>
  )
}

// Normal CDF via the Abramowitz & Stegun 7.1.26 approximation for erf.
// Used to convert a projected point spread into a win probability so the
// win-prob tile stays consistent with the injury-aware projected score.
function normCdf(z) {
  const t = 1 / (1 + 0.2316419 * Math.abs(z))
  const d = 0.3989423 * Math.exp(-z * z / 2)
  const p = d * t * (0.3193815 + t * (-0.3565638 + t * (1.781478 + t * (-1.821256 + t * 1.330274))))
  return z > 0 ? 1 - p : p
}
