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
        setInjuries(i?.by_team?.[String(HAWKS_TEAM_ID)] || i?.players || {})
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
      team: hawksTeam,
      oppTeam,
      leagueAverages,
      injuries,
      teamIsHome: hawksAreHome,
      teamOnB2B: hawksOnB2B,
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
      {backtest && backtest.n_player_games > 0 && (
        <p className="ugpp-mae">
          Yellow <span className="ugpp-mae-swatch">+X.X / -X.X</span> beneath each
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
// for a healthy 5-out roster — a nice built-in sanity check of Phase 8's
// 240-min reallocation logic.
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

// (formatMae + MAE_ORDER removed — per-cell bands now carry the ±MAE)

