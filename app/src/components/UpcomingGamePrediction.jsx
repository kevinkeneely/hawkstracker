import { useEffect, useMemo, useState } from 'react'
import { uniqueGames, runSeason, carryOver, ratingHistoryByDate } from '../lib/elo'
import { predictGame } from '../lib/predictions'
import { projectRoster, computeLeagueAverages } from '../lib/playerProjections'
import { isOnB2B } from '../lib/schedule'

const CURRENT_SEASON = '2026-27'
const PRIOR_SEASON   = '2025-26'
const HAWKS_TEAM_ID  = 1610612737

/**
 * UpcomingGamePrediction — team-level projection for a scheduled Hawks game.
 *
 * Renders four numbers (win prob, projected score, implied spread, implied
 * total) with a short disclosure line clarifying this is our ELO-based
 * projection, not a sportsbook line.
 *
 * Loads the same three files Rolling Power Rating uses, runs ELO through
 * prior + current season, then looks up both teams' current rating + pace
 * + Off/Def rating and hands them to predictGame() in lib/predictions.
 *
 * Future enhancement (Option B in claude/advanced-metrics-plan.md):
 * per-player projections (MIN/PTS/REB/AST) below this block.
 */
export default function UpcomingGamePrediction({ oppTricode, hawksAreHome, gameDate }) {
  const [games25, setGames25] = useState(null)
  const [games26, setGames26] = useState(null)
  const [stats,   setStats]   = useState(null)
  const [error,   setError]   = useState(null)
  // Nov 30 (Option A): also fetch the inputs projectRoster needs so the
  // team card's Hawks score can be the roster-sum (injury-aware) number
  // rather than the team-level ORtg × DRtg × pace number (which doesn't
  // know about out players). Browser caches these — the sibling
  // UpcomingGamePlayerProjections just fetched them a moment ago.
  const [hawksData, setHawksData] = useState(null)
  const [gameLogs,  setGameLogs]  = useState(null)
  const [injuries,  setInjuries]  = useState({})
  const [priors,    setPriors]    = useState(null)

  useEffect(() => {
    let cancelled = false
    Promise.all([
      fetch(`/league_team_games-${PRIOR_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/league_team_games-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/league_team_stats-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/hawksData-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/game_logs-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/injuries-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/player_priors-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
    ])
      .then(([g25, g26, s, h, gl, inj, pr]) => {
        if (cancelled) return
        setGames25(g25?.games_by_team || null)
        setGames26(g26?.games_by_team || null)
        setStats(s || null)
        setHawksData(h)
        setGameLogs(gl)
        setInjuries(inj?.by_team?.[String(HAWKS_TEAM_ID)] || inj?.players || {})
        setPriors(pr)
      })
      .catch((e) => { if (!cancelled) setError(e.message) })
    return () => { cancelled = true }
  }, [])

  const prediction = useMemo(() => {
    if (!games25 || !games26 || !stats) return null
    // Same chain as Rolling Power Rating so the two views stay consistent:
    // prior season full run -> 75% carryover -> walk current season.
    const final25 = runSeason(uniqueGames(games25), {})
    const start26 = carryOver(final25)
    const { finalRatings } = ratingHistoryByDate(uniqueGames(games26), start26)

    const hawksElo = finalRatings[HAWKS_TEAM_ID]
    const oppTeam  = stats.teams.find((t) => t.tricode === oppTricode)
    if (!oppTeam || hawksElo == null) return null
    const oppElo   = finalRatings[oppTeam.id]
    const hawksStats = stats.teams.find((t) => t.id === HAWKS_TEAM_ID)
    if (oppElo == null || !hawksStats) return null

    // Phase 4 (Nov 20): check B2B for both teams. games26 is keyed by
    // team_id; each entry is the team's season game list which already
    // has the right shape for isOnB2B(). Missing gameDate falls back to
    // false (no B2B adjustment) so the prediction gracefully degrades.
    const hawksOnB2B = gameDate ? isOnB2B(games26[HAWKS_TEAM_ID], gameDate) : false
    const oppOnB2B   = gameDate ? isOnB2B(games26[oppTeam.id],   gameDate) : false

    const basePrediction = predictGame({
      hawksElo,
      oppElo,
      hawksStats,
      oppStats: oppTeam,
      hawksAreHome,
      hawksOnB2B,
      oppOnB2B,
    })

    // Nov 30 (Option A): override Hawks score with sum of per-player
    // projections when we have everything needed to compute it. Keeps the
    // team card internally consistent with the Player Projections table
    // below — critical for the injury-aware case where team-level ORtg
    // doesn't know about out players but projectRoster does.
    // Opponent score stays on the team-level path since we don't project
    // opponent players.
    if (!hawksData || !gameLogs) return basePrediction
    const leagueAverages = computeLeagueAverages(stats.teams)
    const gamesByPid = Object.fromEntries(
      (gameLogs.players || []).map((p) => [p.id, p.games])
    )
    const playerPriorsFor = priors
      ? (pid) => priors.players?.[String(pid)] || priors.league
      : null
    const { projections } = projectRoster({
      players: hawksData.players,
      gamesByPid,
      team: hawksStats,
      oppTeam,
      leagueAverages,
      injuries,
      teamIsHome: hawksAreHome,
      teamOnB2B: hawksOnB2B,
      playerPriorsFor,
    })
    const rosterHawksPts = projections.reduce(
      (s, p) => s + (p.dnp ? 0 : (p.pts || 0)),
      0,
    )
    if (!rosterHawksPts) return basePrediction
    const hawksPts = Math.round(rosterHawksPts)
    const oppPts = basePrediction.oppPts
    const spread = oppPts - hawksPts  // Hawks POV: negative = Hawks favored

    // Nov 30: blend ELO-based win-prob with a spread-derived win-prob so the
    // win-prob tile stays internally consistent with the projected score.
    // Pure ELO ignored the score override above; a -7 spread paired with
    // 39% win-prob read as a contradiction. Score-based prob uses Normal
    // CDF with σ ≈ 12 (empirical NBA game-to-game margin std dev). 50/50
    // blend keeps the long-run ELO signal but lets the injury-aware score
    // move the number.
    const spreadWinProb = normCdf(-spread / 12)
    const winProb = 0.5 * basePrediction.winProb + 0.5 * spreadWinProb

    return {
      ...basePrediction,
      hawksPts,
      spread,
      total: hawksPts + oppPts,
      winProb,
    }
  }, [games25, games26, stats, oppTricode, hawksAreHome, gameDate,
      hawksData, gameLogs, injuries, priors])

  // Silent on error / missing data — prediction block is optional context,
  // never a reason the whole upcoming-game page breaks.
  if (error || !prediction) return null

  const { winProb, hawksPts, oppPts, spread, total } = prediction
  const hawksFavored = spread < 0
  // Spread display: always from Hawks POV. Negative = Hawks favored.
  const spreadLabel = hawksFavored
    ? `ATL ${spread.toFixed(1)}`                      // "ATL -3.5"
    : `ATL +${Math.abs(spread).toFixed(1)}`           // "ATL +3.5"

  return (
    <section className="ugp-section" aria-label="Game prediction">
      <h3 className="ugp-title">Hawks Tracker projection</h3>
      <div className="ugp-tiles">
        <div className="ugp-tile">
          <div className="ugp-tile-label">Hawks win prob</div>
          <div className="ugp-tile-value">{Math.round(winProb * 100)}%</div>
        </div>
        <div className="ugp-tile">
          <div className="ugp-tile-label">Projected score</div>
          <div className="ugp-tile-value">
            {hawksAreHome
              ? `ATL ${hawksPts} - ${oppTricode} ${oppPts}`
              : `${oppTricode} ${oppPts} - ATL ${hawksPts}`}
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
        From our ELO + pace-adjusted team ratings. Not a betting line.
      </p>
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
