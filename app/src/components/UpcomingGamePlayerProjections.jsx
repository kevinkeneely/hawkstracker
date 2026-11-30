import { useEffect, useMemo, useState } from 'react'
import { projectRoster, computeLeagueAverages } from '../lib/playerProjections'
import { isOnB2B } from '../lib/schedule'

const CURRENT_SEASON = '2026-27'
const HAWKS_TEAM_ID = 1610612737

/**
 * Per-Hawks-player projection table for an upcoming game. Renders below
 * the team prediction block (UpcomingGamePrediction).
 *
 * 8 stats: MIN / PTS / REB / AST / 3PM / STL / BLK / TOV.
 * - Single-number decimals (e.g. 31.3 MIN, 21.6 PTS).
 * - Sticky Player column, header row + player column visually tinted.
 * - Players flagged Out in the NBA injury report show with "DNP" + 🏥.
 * - Rows sorted by projected MIN descending (rotation on top, bench at
 *   bottom, DNPs last).
 *
 * See lib/playerProjections.js for projection math and the plan doc
 * (claude/advanced-metrics-plan.md "Upcoming Game Prediction" section) for
 * the roadmap. As of Nov 20 this ships Phases 1 + 2 + 3 + 4 + 5:
 *   Phase 1 — baseline per-36 blend + pace adjustment
 *   Phase 2 — per-stat opponent-defense adjustments
 *   Phase 3 — teammate-out usage redistribution
 *   Phase 4 — rest/B2B dock on starters + HCA on scoring  (new)
 *   Phase 5 — backtest + MAE line below the table
 */
export default function UpcomingGamePlayerProjections({ oppTricode, gameDate, hawksAreHome = true, season = CURRENT_SEASON }) {
  const [hawksData,   setHawksData]   = useState(null)
  const [gameLogs,    setGameLogs]    = useState(null)
  const [teamStats,   setTeamStats]   = useState(null)
  const [injuries,    setInjuries]    = useState({})
  const [backtest,    setBacktest]    = useState(null)
  // Phase 4 — league team games, keyed by team_id → array of games.
  // Used to detect whether Hawks or opp played the day before this game.
  const [leagueGames, setLeagueGames] = useState(null)
  // Phase 9 — per-player per-36 priors for padded rate projection.
  // Shape: { league: {per-stat}, players: { <pid>: {per-stat} } }.
  const [priors,      setPriors]      = useState(null)

  useEffect(() => {
    let cancelled = false
    Promise.all([
      fetch(`/hawksData-${season}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/game_logs-${season}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/league_team_stats-${season}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/injuries-${season}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/projection_backtest-${season}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/league_team_games-${season}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/player_priors-${season}.json`).then((r) => (r.ok ? r.json() : null)),
    ])
      .then(([h, g, t, i, b, lg, pr]) => {
        if (cancelled) return
        setHawksData(h)
        setGameLogs(g)
        setTeamStats(t)
        setInjuries(i?.players || {})
        setBacktest(b)
        setLeagueGames(lg?.games_by_team || null)
        setPriors(pr)
      })
      .catch(() => {}) // Optional block — never break the page
    return () => { cancelled = true }
  }, [season])

  // Roster projection (Phase 1+2+3). projectRoster returns both the
  // per-player projections AND Phase-3 context (which key players are
  // Out, whether any redistribution was applied) so the warning
  // subline can render.
  const roster = useMemo(() => {
    if (!hawksData || !gameLogs || !teamStats) return null
    const hawksTeam = teamStats.teams.find((t) => t.id === HAWKS_TEAM_ID)
    const oppTeam   = teamStats.teams.find((t) => t.tricode === oppTricode)
    if (!hawksTeam || !oppTeam) return null
    const leagueAverages = computeLeagueAverages(teamStats.teams)
    const gamesByPid = Object.fromEntries(
      (gameLogs.players || []).map((p) => [p.id, p.games])
    )

    // Phase 4 — detect back-to-back for both teams from league_team_games.
    // Falls back to false if league_team_games hasn't loaded yet or
    // gameDate wasn't passed in — projectRoster defaults keep the old
    // behavior in that case.
    const hawksOnB2B = (leagueGames && gameDate)
      ? isOnB2B(leagueGames[HAWKS_TEAM_ID], gameDate)
      : false

    // Phase 9 priors resolver: per-player prior → league fallback → null
    // (lib falls back to pre-Phase-9 70/30 blend). priors file may not have
    // shipped yet at the start of a new season → graceful null.
    const playerPriorsFor = priors
      ? (pid) => priors.players?.[String(pid)] || priors.league
      : null

    const { projections, missingKeyPlayers, redistributionApplied } = projectRoster({
      players: hawksData.players,
      gamesByPid,
      hawksTeam,
      oppTeam,
      leagueAverages,
      injuries,
      hawksAreHome,
      hawksOnB2B,
      playerPriorsFor,
    })

    // Sort: non-DNP rotation first by projected MIN desc, DNP rows last.
    const sorted = projections.slice().sort((a, b) => {
      if (a.dnp && !b.dnp) return 1
      if (!a.dnp && b.dnp) return -1
      return (b.min ?? -1) - (a.min ?? -1)
    })

    return { rows: sorted, missingKeyPlayers, redistributionApplied }
  }, [hawksData, gameLogs, teamStats, injuries, oppTricode, leagueGames, gameDate, hawksAreHome, priors])

  const rows = roster?.rows

  if (!rows) return null

  return (
    <section className="ugpp-section" aria-label="Player projections">
      <h3 className="ugpp-title">Player projections</h3>
      {roster?.missingKeyPlayers?.length > 0 && (
        <p className="ugpp-missing-warning">
          ⚠ Projections adjusted for missing teammates:{' '}
          {roster.missingKeyPlayers.map((p) => p.name).join(', ')}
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
                  {r.player.name}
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
                    <Cell value={r.min}  mae={backtest?.mae?.min}  />
                    <Cell value={r.pts}  mae={backtest?.mae?.pts}  />
                    <Cell value={r.reb}  mae={backtest?.mae?.reb}  />
                    <Cell value={r.ast}  mae={backtest?.mae?.ast}  />
                    <Cell value={r.fg3m} mae={backtest?.mae?.fg3m} />
                    <Cell value={r.stl}  mae={backtest?.mae?.stl}  />
                    <Cell value={r.blk}  mae={backtest?.mae?.blk}  />
                    <Cell value={r.tov}  mae={backtest?.mae?.tov}  />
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
        Blends 70% season + 30% last-10 per-36 rates, projected minutes from
        last-10 average, pace &amp; opponent-defense adjusted. Out players
        show as DNP. Early-season samples are noisy.
      </p>
      {backtest && backtest.n_player_games > 0 && (
        <p className="ugpp-mae">
          Yellow <span className="ugpp-mae-swatch">±X.X</span> beneath each projection
          is this stat's mean absolute error — how far off the model is typically,
          measured across {backtest.n_games} games ({backtest.n_player_games} player-games)
          in our league-wide backtest.
        </p>
      )}
    </section>
  )
}

function fmt(v) {
  if (v == null) return '—'
  return v.toFixed(1)
}

// Sum one stat across playing rows (DNP rows contribute 0 — they're not playing).
// Used by the <tfoot> "Projected Totals" row. MIN sum should hover near 240
// for a healthy 5-out roster — a nice built-in sanity check of Phase 8's
// 240-min reallocation logic.
function sumFmt(rows, key) {
  const total = rows.reduce((acc, r) => acc + (r.dnp ? 0 : (r[key] ?? 0)), 0)
  return total.toFixed(1)
}

// Per-cell projection + uncertainty band. The value renders as the primary
// line; the ±MAE from the backtest renders as a muted secondary line below.
// Band is suppressed when the projection is 0 (avoids "0 ± 0.5 BLK" absurdity)
// or when the backtest hasn't loaded yet. #25 v1 (Silver lesson 8).
function Cell({ value, mae }) {
  const showBand = mae != null && value != null && value > 0
  return (
    <td>
      <div className="ugpp-cell-value">{fmt(value)}</div>
      {showBand && (
        <div className="ugpp-cell-band" aria-label={`uncertainty ± ${mae.toFixed(1)}`}>
          ±{mae.toFixed(1)}
        </div>
      )}
    </td>
  )
}

// (formatMae + MAE_ORDER removed — per-cell bands now carry the ±MAE)

