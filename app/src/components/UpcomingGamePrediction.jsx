import { useEffect, useMemo, useState } from 'react'
import { uniqueGames, runSeason, carryOver, ratingHistoryByDate } from '../lib/elo'
import { predictGame } from '../lib/predictions'
import { projectRoster, computeLeagueAverages } from '../lib/playerProjections'
import { isOnB2B } from '../lib/schedule'
import { HAWKS_TEAM_ID, TRICODE_TO_TEAM_ID } from '../lib/teamIds'

const CURRENT_SEASON = '2026-27'
const PRIOR_SEASON   = '2025-26'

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
 * Score override (Nov 30, #32 Session 3 Step D):
 * Both scores are overridden with sum-of-per-player-projections (injury
 * aware) when the data is available. Hawks side shipped in the early-AM
 * session; opp side shipped in Session 3 Step D. The win-prob tile stays
 * internally consistent with the projected score via a 50/50 blend of the
 * ELO-derived prob and a spread-derived prob (Normal CDF, σ=12).
 */
export default function UpcomingGamePrediction({ oppTricode, hawksAreHome, gameDate }) {
  const [games25, setGames25] = useState(null)
  const [games26, setGames26] = useState(null)
  const [stats,   setStats]   = useState(null)
  const [error,   setError]   = useState(null)

  // Inputs for both teams' projectRoster calls. Hawks fetches unchanged
  // from the Nov 30 early-AM ship; opp side added in Step D.
  const [hawksData,    setHawksData]    = useState(null)  // Hawks roster + metadata
  const [gameLogs,     setGameLogs]     = useState(null)  // Hawks per-player games
  const [teamRosters,  setTeamRosters]  = useState(null)  // All-teams roster file (opp roster source)
  const [oppGameLogs,  setOppGameLogs]  = useState(null)  // Opp team's per-player games
  // injuries now stores the WHOLE file ({players, by_team}) instead of
  // just the Hawks sub-dict. Per-team lookups happen inside useMemo so we
  // can resolve both Hawks and opp without re-fetching.
  const [injuries,     setInjuries]     = useState(null)
  const [priors,       setPriors]       = useState(null)

  // Resolve oppTeamId synchronously from the static map so the opp-side
  // fetches can happen in the same Promise.all as everything else.
  // Undefined for an unknown tricode → opp fetches skipped; oppPts falls
  // back to the team-level ORtg×DRtg×pace prediction (graceful degrade).
  const oppTeamId = TRICODE_TO_TEAM_ID[oppTricode]

  useEffect(() => {
    let cancelled = false
    const sharedFetches = [
      fetch(`/league_team_games-${PRIOR_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/league_team_games-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/league_team_stats-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/hawksData-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/game_logs-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/injuries-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/player_priors-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/team_rosters-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
    ]
    // Opp game logs are per-team files from Option Z. Only fetch when we
    // know who the opp is. null when unknown → opp score falls back below.
    const oppLogsFetch = oppTeamId
      ? fetch(`/team_game_logs/${oppTeamId}-${CURRENT_SEASON}.json`).then((r) => (r.ok ? r.json() : null))
      : Promise.resolve(null)

    Promise.all([...sharedFetches, oppLogsFetch])
      .then(([g25, g26, s, h, gl, inj, pr, tr, ogl]) => {
        if (cancelled) return
        setGames25(g25?.games_by_team || null)
        setGames26(g26?.games_by_team || null)
        setStats(s || null)
        setHawksData(h)
        setGameLogs(gl)
        setInjuries(inj || null)
        setPriors(pr)
        setTeamRosters(tr)
        setOppGameLogs(ogl)
      })
      .catch((e) => { if (!cancelled) setError(e.message) })
    return () => { cancelled = true }
  }, [oppTeamId])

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

    // Shared helpers for the two roster-sum overrides below.
    const leagueAverages = computeLeagueAverages(stats.teams)
    const playerPriorsFor = priors
      ? (pid) => priors.players?.[String(pid)] || priors.league
      : null
    const hawksInjuries = injuries?.by_team?.[String(HAWKS_TEAM_ID)] || injuries?.players || {}
    const oppInjuries   = oppTeam ? (injuries?.by_team?.[String(oppTeam.id)] || {}) : {}

    // ─── Hawks score override (shipped Nov 30 early AM, unchanged) ───
    // Override Hawks score with sum of per-player projections when we have
    // everything needed. Keeps the team card internally consistent with
    // the Hawks Player Projections table on BoxScorePage — critical for
    // the injury-aware case where team-level ORtg doesn't know about out
    // players but projectRoster does.
    let hawksPts = basePrediction.hawksPts
    if (hawksData && gameLogs) {
      const hawksGamesByPid = Object.fromEntries(
        (gameLogs.players || []).map((p) => [p.id, p.games])
      )
      const { projections: hawksProj } = projectRoster({
        players: hawksData.players,
        gamesByPid: hawksGamesByPid,
        team: hawksStats,
        oppTeam,
        leagueAverages,
        injuries: hawksInjuries,
        teamIsHome: hawksAreHome,
        teamOnB2B: hawksOnB2B,
        playerPriorsFor,
      })
      const rosterHawksPts = hawksProj.reduce(
        (s, p) => s + (p.dnp ? 0 : (p.pts || 0)),
        0,
      )
      if (rosterHawksPts) hawksPts = Math.round(rosterHawksPts)
    }

    // ─── Opp score override (Step D) ───
    // Mirror of the Hawks override: opp score = sum of per-player opp
    // projections (injury-aware) when we have the roster + game logs for
    // that team. From opp's perspective they are the "team" and ATL is
    // the opponent — swap the team/oppTeam and teamIsHome flags into
    // projectRoster accordingly.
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
        oppTeam: hawksStats,
        leagueAverages,
        injuries: oppInjuries,
        teamIsHome: !hawksAreHome,
        teamOnB2B: oppOnB2B,
        playerPriorsFor,
      })
      const rosterOppPts = oppProjPlayers.reduce(
        (s, p) => s + (p.dnp ? 0 : (p.pts || 0)),
        0,
      )
      if (rosterOppPts) oppPts = Math.round(rosterOppPts)
    }

    const spread = oppPts - hawksPts  // Hawks POV: negative = Hawks favored

    // Nov 30: blend ELO-based win-prob with a spread-derived win-prob so the
    // win-prob tile stays internally consistent with the projected score.
    // Pure ELO ignored the score overrides above; a -7 spread paired with
    // 39% win-prob read as a contradiction. Score-based prob uses Normal
    // CDF with σ ≈ 12 (empirical NBA game-to-game margin std dev). 50/50
    // blend keeps the long-run ELO signal but lets the injury-aware score
    // move the number.
    const spreadWinProb = normCdf(-spread / 12)
    const winProb = 0.5 * basePrediction.winProb + 0.5 * spreadWinProb

    return {
      ...basePrediction,
      hawksPts,
      oppPts,
      spread,
      total: hawksPts + oppPts,
      winProb,
    }
  }, [games25, games26, stats, oppTricode, oppTeamId, hawksAreHome, gameDate,
      hawksData, gameLogs, teamRosters, oppGameLogs, injuries, priors])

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
        From our ELO + pace-adjusted team ratings + per-player projections.
        Not a betting line.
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
