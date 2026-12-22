import { useEffect, useState } from 'react'
import { BLOB_BOXSCORE_BASE } from '../lib/blob'
import TeamLogo from './TeamLogo'

/**
 * GameRecap — period-by-period scoring + ORTG panel for completed games.
 * Sits between the final-score header and the Traditional/Hustle/etc.
 * category tabs on BoxScorePage.
 *
 * Data sources:
 *   - BoxScoreSummaryV3 (<gid>-summary.json on R2) — periods[] per team
 *   - BoxScoreAdvancedV3 (<gid>-advanced.json on R2) — offensiveRating per team
 *
 * Both fetched in parallel; the panel degrades gracefully when either
 * is missing (period table hides if summary absent, ORTG column hides
 * if advanced absent, whole panel hides if both absent).
 *
 * Projection fields (W-Prob, pScore) explicitly NOT included — hidden
 * behind SHOW_PROJECTIONS per post-launch-followups #49. When that flag
 * flips back on for the paywall rollout, add those columns here.
 *
 * Props:
 *   gameId    — NBA game_id (string)
 *   teams     — ordered list of tricodes to render (matches BoxScorePage ordering)
 *   teamScores — {tricode: final_pts} for header totals
 */
export default function GameRecap({ gameId, teams, teamScores }) {
  const [summary, setSummary] = useState(null)
  const [advanced, setAdvanced] = useState(null)
  const [loaded, setLoaded] = useState(false)

  useEffect(() => {
    let cancelled = false
    setSummary(null)
    setAdvanced(null)
    setLoaded(false)
    const fetchJson = (suffix) =>
      fetch(`${BLOB_BOXSCORE_BASE}/${gameId}${suffix}.json`)
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null)
    Promise.all([fetchJson('-summary'), fetchJson('-advanced')]).then(
      ([s, a]) => {
        if (cancelled) return
        setSummary(s?.boxScoreSummary || null)
        setAdvanced(a?.boxScoreAdvanced || null)
        setLoaded(true)
      }
    )
    return () => {
      cancelled = true
    }
  }, [gameId])

  // Per-tricode lookups from the two sources
  const periodsBy = {}
  const ortgBy = {}
  if (summary) {
    for (const side of ['homeTeam', 'awayTeam']) {
      const t = summary[side]
      if (t?.teamTricode) periodsBy[t.teamTricode] = t.periods || []
    }
  }
  if (advanced) {
    for (const side of ['homeTeam', 'awayTeam']) {
      const t = advanced[side]
      if (t?.teamTricode) {
        ortgBy[t.teamTricode] = t.statistics?.offensiveRating ?? null
      }
    }
  }

  const havePeriods = Object.keys(periodsBy).length > 0
  const haveOrtg = Object.keys(ortgBy).length > 0
  if (loaded && !havePeriods && !haveOrtg) return null  // nothing to show
  if (!loaded) return null  // skip flash; the rest of the page loads fast

  // Column count for the period table: max periods any team has.
  const maxPeriods = Math.max(
    0,
    ...teams.map((t) => (periodsBy[t] || []).length)
  )
  const periodCols = Array.from({ length: maxPeriods }, (_, i) => i + 1)

  return (
    <section className="game-recap">
      {havePeriods && (
        <table className="game-recap-periods">
          <thead>
            <tr>
              <th className="game-recap-team-th" />
              {periodCols.map((p) => (
                <th key={p}>{p}</th>
              ))}
              <th className="game-recap-total-th">T</th>
            </tr>
          </thead>
          <tbody>
            {teams.map((t) => {
              const periods = periodsBy[t] || []
              return (
                <tr key={t}>
                  <td className="game-recap-team">
                    <TeamLogo tricode={t} size={16} />
                    <span className="game-recap-tricode">{t}</span>
                  </td>
                  {periodCols.map((p) => {
                    const period = periods.find((x) => x.period === p)
                    return <td key={p}>{period?.score ?? '—'}</td>
                  })}
                  <td className="game-recap-total">{teamScores?.[t] ?? '—'}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}

      {haveOrtg && (
        <div className="game-recap-metrics">
          <div className="game-recap-metric-header">
            <span className="game-recap-metric-label">ORTG</span>
          </div>
          {teams.map((t) => (
            <div key={t} className="game-recap-metric-row">
              <span className="game-recap-metric-team">
                <TeamLogo tricode={t} size={16} />
                <span className="game-recap-tricode">{t}</span>
              </span>
              <span className="game-recap-metric-value">
                {ortgBy[t] != null ? Number(ortgBy[t]).toFixed(1) : '—'}
              </span>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}
