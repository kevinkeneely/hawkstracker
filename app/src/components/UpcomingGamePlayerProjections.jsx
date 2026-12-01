import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { projectRoster, computeLeagueAverages } from '../lib/playerProjections'
import { isOnB2B } from '../lib/schedule'
import { colorFor } from '../lib/teamColors'

const CURRENT_SEASON = '2026-27'
const HAWKS_TEAM_ID = 1610612737

/**
 * Per-player projection table for an upcoming game. Generic over which team
 * is being projected — Hawks by default, opponent when `teamId` is passed.
 *
 * Renders below the team prediction block (UpcomingGamePrediction) for the
 * Hawks side; also rendered a second time on BoxScorePage with teamId set
 * to the opponent's id, for the opp side (Session 3 of #32).
 *
 * 8 stats: MIN / PTS / REB / AST / 3PM / STL / BLK / TOV. Each cell shows the
 * projection plus an asymmetric +p90 / -p10 uncertainty band bucketed by
 * projected MIN. See lib/playerProjections.js for projection math.
 *
 * Phases live inside the projection math (NOT this component): 1 (baseline
 * blend + pace), 2 (per-stat opp-defense), 3 (teammate-out usage
 * redistribution), 4 (rest/B2B/HCA), 5 (backtest harness), 7 (league-wide
 * harness), 8 (EWMA minutes), 8e (240-min team budget normalization), 9
 * (per-stat padding with per-player priors), 9b (K-value tuning).
 *
 * Data sources differ between Hawks and opp paths:
 *   Hawks (teamId === HAWKS_TEAM_ID):
 *     - roster:    /hawksData-<SEASON>.json  →  .players
 *     - game logs: /game_logs-<SEASON>.json  →  .players[].games
 *   Opp (teamId !== HAWKS_TEAM_ID):
 *     - roster:    /team_rosters-<SEASON>.json  →  .teams[teamId].players
 *     - game logs: /team_game_logs/<teamId>-<SEASON>.json  →  .players[].games
 *
 * Both paths feed projectRoster with the same normalized shape, so the
 * projection math doesn't know which team it's projecting.
 */
export default function UpcomingGamePlayerProjections({
  teamId = HAWKS_TEAM_ID,
  oppTricode,
  gameDate,
  teamIsHome = true,
  season = CURRENT_SEASON,
}) {
  const isHawks = teamId === HAWKS_TEAM_ID

  // Roster-source state — populated differently per path, but both end up
  // producing { players: [...], gamesByPid: {...} } downstream.
  const [hawksData,     setHawksData]     = useState(null)   // Hawks path
  const [gameLogs,      setGameLogs]      = useState(null)   // Hawks path
  const [teamRosters,   setTeamRosters]   = useState(null)   // Opp path
  const [teamGameLogs,  setTeamGameLogs]  = useState(null)   // Opp path

  // Shared state — identical shape/source for both paths.
  const [teamStats,     setTeamStats]     = useState(null)
  const [injuries,      setInjuries]      = useState({})
  const [backtest,      setBacktest]      = useState(null)
  const [leagueGames,   setLeagueGames]   = useState(null)
  const [priors,        setPriors]        = useState(null)

  useEffect(() => {
    let cancelled = false

    // Shared fetches — identical for Hawks and opp paths.
    const sharedFetches = [
      fetch(`/league_team_stats-${season}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/injuries-${season}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/projection_backtest-${season}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/league_team_games-${season}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/player_priors-${season}.json`).then((r) => (r.ok ? r.json() : null)),
    ]

    // Roster + game-log fetches branch by path. Hawks keeps the existing
    // hawksData + game_logs sources (richer per-game fields incl. advanced
    // stats); opp uses the per-team split files shipped by Option Z.
    const rosterFetches = isHawks
      ? [
          fetch(`/hawksData-${season}.json`).then((r) => (r.ok ? r.json() : null)),
          fetch(`/game_logs-${season}.json`).then((r) => (r.ok ? r.json() : null)),
        ]
      : [
          fetch(`/team_rosters-${season}.json`).then((r) => (r.ok ? r.json() : null)),
          fetch(`/team_game_logs/${teamId}-${season}.json`).then((r) => (r.ok ? r.json() : null)),
        ]

    Promise.all([...sharedFetches, ...rosterFetches])
      .then(([t, i, b, lg, pr, rosterSrc, logsSrc]) => {
        if (cancelled) return
        setTeamStats(t)
        setInjuries(i?.by_team?.[String(teamId)] || (isHawks ? (i?.players || {}) : {}))
        setBacktest(b)
        setLeagueGames(lg?.games_by_team || null)
        setPriors(pr)
        if (isHawks) {
          setHawksData(rosterSrc)
          setGameLogs(logsSrc)
        } else {
          setTeamRosters(rosterSrc)
          setTeamGameLogs(logsSrc)
        }
      })
      .catch(() => {}) // Optional block — never break the page
    return () => { cancelled = true }
  }, [season, teamId, isHawks])

  // Normalize roster into projectRoster's expected shape regardless of source.
  // Hawks players carry {id, name, pos, ...}; team_rosters carries
  // {player_id, name, position, number}. Projection math reads .id/.name/.pos
  // only (see lib/playerProjections.js).
  const roster = useMemo(() => {
    if (!teamStats) return null

    let players, gamesByPid
    if (isHawks) {
      if (!hawksData || !gameLogs) return null
      players = hawksData.players
      gamesByPid = Object.fromEntries(
        (gameLogs.players || []).map((p) => [p.id, p.games])
      )
    } else {
      if (!teamRosters || !teamGameLogs) return null
      const teamRoster = teamRosters.teams?.[String(teamId)]
      if (!teamRoster) return null
      players = (teamRoster.players || []).map((p) => ({
        id: p.player_id,
        name: p.name,
        pos: p.position,
      }))
      gamesByPid = Object.fromEntries(
        (teamGameLogs.players || []).map((p) => [p.id, p.games])
      )
    }

    const team    = teamStats.teams.find((t) => t.id === teamId)
    const oppTeam = teamStats.teams.find((t) => t.tricode === oppTricode)
    if (!team || !oppTeam) return null
    const leagueAverages = computeLeagueAverages(teamStats.teams)

    // Phase 4 — back-to-back detection from league_team_games.
    const teamOnB2B = (leagueGames && gameDate)
      ? isOnB2B(leagueGames[teamId], gameDate)
      : false

    // Phase 9 priors resolver: per-player prior → league fallback → null
    // (lib falls back to pre-Phase-9 70/30 blend). priors file may not have
    // shipped yet at the start of a new season → graceful null.
    const playerPriorsFor = priors
      ? (pid) => priors.players?.[String(pid)] || priors.league
      : null

    const { projections, missingKeyPlayers, redistributionApplied } = projectRoster({
      players,
      gamesByPid,
      team,
      oppTeam,
      leagueAverages,
      injuries,
      teamIsHome,
      teamOnB2B,
      playerPriorsFor,
    })

    // Sort: non-DNP rotation first by projected MIN desc, DNP rows last.
    const sorted = projections.slice().sort((a, b) => {
      if (a.dnp && !b.dnp) return 1
      if (!a.dnp && b.dnp) return -1
      return (b.min ?? -1) - (a.min ?? -1)
    })

    return { rows: sorted, missingKeyPlayers, redistributionApplied }
  }, [isHawks, teamId, hawksData, gameLogs, teamRosters, teamGameLogs,
      teamStats, injuries, oppTricode, leagueGames, gameDate, teamIsHome, priors])

  const rows = roster?.rows

  if (!rows) return null

  // Team identity for the header (name, tricode, W-L). `teamStats` already
  // loaded by this point — we found `team` inside the roster useMemo above
  // but need its fields in the render tree too.
  const teamForHeader = teamStats?.teams?.find((t) => t.id === teamId)

  return (
    <section
      className="ugpp-section"
      aria-label="Player projections"
      style={{ borderLeftColor: colorFor(teamId), borderLeftWidth: '6px' }}
    >
      <div className="ugpp-header-row">
        <h3 className="ugpp-title">
          {teamForHeader ? `${teamForHeader.name} (${teamForHeader.tricode})` : 'Player projections'}
        </h3>
        {teamForHeader && (
          <span className="ugpp-record-pill">
            {teamForHeader.w}-{teamForHeader.l}
          </span>
        )}
      </div>
      {roster?.missingKeyPlayers && (() => {
        // Q5: split the missing-teammates banner by reason. "G League" /
        // "Two-Way" are roster assignments, not injuries — surfacing them
        // under a different label is more honest about who's unavailable
        // vs. who's injured. Hidden lines when the bucket is empty, so a
        // typical game shows just the Out line.
        const isGLeague = (reason) => {
          if (!reason) return false
          const r = reason.toLowerCase()
          return r.includes('g league') || r.includes('g-league')
              || r.includes('two-way') || r.includes('two way')
        }
        const outPlayers = roster.missingKeyPlayers.filter((p) => !isGLeague(p.reason))
        const glPlayers  = roster.missingKeyPlayers.filter((p) =>  isGLeague(p.reason))
        return (
          <>
            {outPlayers.length > 0 && (
              <p className="ugpp-missing-warning">
                ⚠ Out: {outPlayers.map((p) => p.name).join(', ')}
              </p>
            )}
            {glPlayers.length > 0 && (
              <p className="ugpp-missing-warning">
                ⚠ Assigned to G League: {glPlayers.map((p) => p.name).join(', ')}
              </p>
            )}
          </>
        )
      })()}
      {backtest && backtest.n_player_games > 0 && (
        <p className="ugpp-mae">
          Green <span className="ugpp-mae-swatch">+X.X / -X.X</span> beneath each
          projection shows our 80% prediction interval for that stat and that
          player's role (fringe / rotation / starter) — the typical range actual
          results land in, measured across {backtest.n_games} games
          ({backtest.n_player_games} player-games) in our league-wide backtest.
        </p>
      )}
      <div className="ugpp-table-wrap">
        <table className="ugpp-table">
          <thead>
            <tr>
              <th className="ugpp-col-player">Player</th>
              <th>MIN</th>
              <th>PTS</th>
              <th>REB</th>
              <th>AST</th>
              <th>3PM</th>
              <th>STL</th>
              <th>BLK</th>
              <th>TOV</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.player.id} className={r.dnp ? 'ugpp-row-dnp' : ''}>
                <td className="ugpp-col-player">
                  {/* Dec 1: wrapped in Link. Was plain text before. */}
                  <Link to={`/players/${r.player.id}`} className="leader-player-link">
                    {r.player.name}
                  </Link>
                  {r.injuryStatus && (
                    <span
                      className="ugpp-injury-icon"
                      title={r.injuryReason ? `${r.injuryStatus} — ${r.injuryReason}` : r.injuryStatus}
                      aria-label={`Injury: ${r.injuryStatus}`}
                    >
                      🏥
                    </span>
                  )}
                </td>
                {r.dnp ? (
                  <td colSpan={8} className="ugpp-dnp-cell">
                    DNP {r.dnpReason ? `— ${r.dnpReason}` : ''}
                  </td>
                ) : (
                  <>
                    <Cell value={r.min}  stat="min"  bucket={bucketForMin(r.min)} backtest={backtest} />
                    <Cell value={r.pts}  stat="pts"  bucket={bucketForMin(r.min)} backtest={backtest} />
                    <Cell value={r.reb}  stat="reb"  bucket={bucketForMin(r.min)} backtest={backtest} />
                    <Cell value={r.ast}  stat="ast"  bucket={bucketForMin(r.min)} backtest={backtest} />
                    <Cell value={r.fg3m} stat="fg3m" bucket={bucketForMin(r.min)} backtest={backtest} />
                    <Cell value={r.stl}  stat="stl"  bucket={bucketForMin(r.min)} backtest={backtest} />
                    <Cell value={r.blk}  stat="blk"  bucket={bucketForMin(r.min)} backtest={backtest} />
                    <Cell value={r.tov}  stat="tov"  bucket={bucketForMin(r.min)} backtest={backtest} />
                  </>
                )}
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="ugpp-totals-row">
              <td className="ugpp-col-player">Projected Totals</td>
              <td>{sumFmt(rows, 'min')}</td>
              <td>{sumFmt(rows, 'pts')}</td>
              <td>{sumFmt(rows, 'reb')}</td>
              <td>{sumFmt(rows, 'ast')}</td>
              <td>{sumFmt(rows, 'fg3m')}</td>
              <td>{sumFmt(rows, 'stl')}</td>
              <td>{sumFmt(rows, 'blk')}</td>
              <td>{sumFmt(rows, 'tov')}</td>
            </tr>
          </tfoot>
        </table>
      </div>
      <p className="ugpp-note">
        Rosters and injuries refresh daily from NBA.com; a same-day waiver,
        trade, or last-minute injury won't appear until tomorrow's refresh.
      </p>
      <p className="ugpp-note">
        Blends 70% season + 30% last-10 per-36 rates, projected minutes from
        last-10 average, pace &amp; opponent-defense adjusted. Out players
        show as DNP. Early-season samples are noisy.
      </p>
    </section>
  )
}

function fmt(v) {
  if (v == null) return '—'
  return v.toFixed(1)
}

// Sum one stat across playing rows (DNP rows contribute 0 — they're not playing).
// Used by the <tfoot> "Projected Totals" row. MIN sum should hover near 240
// for a healthy 5-out roster — a nice built-in sanity check of Phase 8e's
// 240-min team budget normalization.
function sumFmt(rows, key) {
  const total = rows.reduce((acc, r) => acc + (r.dnp ? 0 : (r[key] ?? 0)), 0)
  return total.toFixed(1)
}

// Projection minute-bucket (matches the Phase 7 backtest harness scheme).
// Used to look up the right bucket-specific p10 / p90 residual band for each
// projection. Fringe / rotation / starter projections have very different
// uncertainty profiles — starters miss by ~3× what fringe players miss.
function bucketForMin(projMin) {
  if (projMin == null) return 'all'
  if (projMin < 15) return 'fringe'
  if (projMin < 28) return 'rotation'
  return 'starter'
}

// Per-cell projection + uncertainty band. Primary line = projection; muted
// yellow sub-line = asymmetric +p90 / -p10 residual band from the Phase 7
// league-wide backtest, bucketed by projected MIN so starters get wider bands
// than fringe players. Falls back to symmetric ±MAE when p10/p90 aren't in
// the backtest file (backward compat with pre-#25-v2 JSON). Band suppressed
// when projection is 0 (no "0 ± 0.5 BLK" absurdity) or when backtest hasn't
// loaded. #25 v2 (Silver lesson 8, empirical quantile bands).
function Cell({ value, stat, bucket, backtest }) {
  const show = value != null && value > 0 && backtest
  // Prefer bucket-specific; fall back to 'all' bucket; then to top-level mae.
  const bucketData = backtest?.per_model?.current?.[bucket] || backtest?.per_model?.current?.all
  const p10 = bucketData?.p10?.[stat]
  const p90 = bucketData?.p90?.[stat]
  const mae = bucketData?.mae?.[stat] ?? backtest?.mae?.[stat]
  const hasQuantiles = p10 != null && p90 != null
  const hasBand = show && (hasQuantiles || mae != null)
  return (
    <td>
      <div className="ugpp-cell-value">{fmt(value)}</div>
      {hasBand && (
        hasQuantiles
          ? <div className="ugpp-cell-band" aria-label={`uncertainty +${p90.toFixed(1)} / ${p10.toFixed(1)}`}>
              +{p90.toFixed(1)} / {p10.toFixed(1)}
            </div>
          : <div className="ugpp-cell-band" aria-label={`uncertainty ± ${mae.toFixed(1)}`}>
              ±{mae.toFixed(1)}
            </div>
      )}
    </td>
  )
}
