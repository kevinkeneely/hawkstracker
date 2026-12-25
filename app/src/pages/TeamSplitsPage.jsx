import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { TRICODE_TO_TEAM_ID } from '../lib/teamIds'

/**
 * TeamSplitsPage — team-scoped per-quarter splits at /{tricode}/splits.
 *
 * Phase 2 Ship 4 UI (Dec 25, 2026), team-detail view. Full Option Q stat
 * set: rows are 8 stats (NET/OFF/DEF/Pace/eFG/TOV/OREB/FTR), columns are
 * the 5 periods (Q1/Q2/Q3/Q4/OT). Reached by clicking a team on the
 * league-wide /splits page.
 *
 * NET row shows rank-colored pills + per-quarter league-rank badge.
 * OFF/DEF/Pace rows show plain values (ranks not computed in the pipeline
 * for these; if we want them later, parallel per-stat ranks in the JSON
 * are cheap to add).
 */
const QUARTERS = ['Q1', 'Q2', 'Q3', 'Q4', 'OT']

const STAT_ROWS = [
  { id: 'net_rtg',  label: 'NET',   fmt: (v) => v == null ? '—' : (v > 0 ? '+' : '') + v.toFixed(1), rankBadge: true },
  { id: 'off_rtg',  label: 'OFF',   fmt: (v) => v == null ? '—' : v.toFixed(1) },
  { id: 'def_rtg',  label: 'DEF',   fmt: (v) => v == null ? '—' : v.toFixed(1) },
  { id: 'pace',     label: 'Pace',  fmt: (v) => v == null ? '—' : v.toFixed(1) },
  { id: 'efg_pct',  label: 'eFG%',  fmt: (v) => v == null ? '—' : (v * 100).toFixed(1) + '%' },
  { id: 'tov_pct',  label: 'TOV%',  fmt: (v) => v == null ? '—' : (v * 100).toFixed(1) + '%' },
  { id: 'oreb_pct', label: 'OREB%', fmt: (v) => v == null ? '—' : (v * 100).toFixed(1) + '%' },
  { id: 'ftr',      label: 'FTR',   fmt: (v) => v == null ? '—' : v.toFixed(3) },
]

export default function TeamSplitsPage({ season = '2026-27' }) {
  const { tricode } = useParams()
  const upper = (tricode || '').toUpperCase()
  const teamId = TRICODE_TO_TEAM_ID[upper]
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    if (!season) return
    let cancelled = false
    setData(null); setError(null)
    fetch(`/team_quarters-${season}.json`)
      .then(async (r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        const text = await r.text()
        try { return JSON.parse(text) } catch { throw new Error('NOT_JSON') }
      })
      .then((d) => { if (!cancelled) setData(d) })
      .catch((e) => { if (!cancelled) setError(e.message) })
    return () => { cancelled = true }
  }, [season])

  const team = data?.teams?.[String(teamId)]

  if (!teamId) return (
    <section className="splits-page">
      <p className="muted">Unknown team: <code>{tricode}</code>.</p>
    </section>
  )
  if (error) return (
    <section className="splits-page">
      <h2>{upper} — Per-Quarter Splits</h2>
      <p className="muted">Per-quarter splits aren't available for the {season} season.</p>
    </section>
  )
  if (!data || !team) return (
    <section className="splits-page">
      <h2>{upper} — Per-Quarter Splits</h2>
      <p className="muted">Loading…</p>
    </section>
  )

  return (
    <section className="splits-page">
      <div className="splits-breadcrumb">
        <Link to="/splits" className="splits-back-link">← Back to all teams</Link>
      </div>
      <h2>{upper} — Per-Quarter Splits</h2>
      <p className="muted splits-sub">
        Across {team.games} games this season. Rank badge on the NET row shows league position (1 = best in that quarter).
      </p>

      <div className="table-wrap splits-table-wrap">
        <table className="splits-table splits-team-table">
          <thead>
            <tr>
              <th className="splits-stat-col">Stat</th>
              {QUARTERS.map((q) => (
                <th key={q}>{q}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {STAT_ROWS.map((row) => (
              <tr key={row.id}>
                <td className="splits-stat-col">{row.label}</td>
                {QUARTERS.map((q) => {
                  const entry = team.quarters[q] || {}
                  const val = entry[row.id]
                  const netRank = row.id === 'net_rtg' ? entry.net_rank : null
                  const pillClass = row.id === 'net_rtg' ? netRankClass(netRank) : ''
                  return (
                    <td key={q}>
                      <span className={`splits-pill ${pillClass}`}>{row.fmt(val)}</span>
                      {row.rankBadge && netRank != null && (
                        <span className="splits-rank-badge">#{netRank}</span>
                      )}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <p className="muted splits-footer">
        OT combines all overtime periods across the {team.quarters.OT?.games_with_ot ?? 0} games that reached one.
        Pace is possessions per 48 min of game time, computed from real elapsed seconds in each period.
      </p>
    </section>
  )
}

function netRankClass(rank) {
  if (rank == null) return ''
  if (rank <= 10) return 'ts-value-good'
  if (rank >= 21) return 'ts-value-bad'
  return 'ts-value-mid'
}
