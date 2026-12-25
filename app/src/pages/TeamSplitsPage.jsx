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
  // direction: 'higher' = higher-is-better, 'lower' = lower-is-better
  // (DEF, TOV% — invert the rank scale), 'neutral' = no good/bad direction
  // (Pace — always mid-gray pill, but the rank badge still shows position).
  { id: 'net_rtg',  label: 'NET',   fmt: (v) => v == null ? '—' : (v > 0 ? '+' : '') + v.toFixed(1), direction: 'higher' },
  { id: 'off_rtg',  label: 'OFF',   fmt: (v) => v == null ? '—' : v.toFixed(1),                     direction: 'higher' },
  { id: 'def_rtg',  label: 'DEF',   fmt: (v) => v == null ? '—' : v.toFixed(1),                     direction: 'lower' },
  { id: 'pace',     label: 'Pace',  fmt: (v) => v == null ? '—' : v.toFixed(1),                     direction: 'neutral' },
  { id: 'efg_pct',  label: 'eFG%',  fmt: (v) => v == null ? '—' : (v * 100).toFixed(1) + '%',       direction: 'higher' },
  { id: 'tov_pct',  label: 'TOV%',  fmt: (v) => v == null ? '—' : (v * 100).toFixed(1) + '%',       direction: 'lower' },
  { id: 'oreb_pct', label: 'OREB%', fmt: (v) => v == null ? '—' : (v * 100).toFixed(1) + '%',       direction: 'higher' },
  { id: 'ftr',      label: 'FTR',   fmt: (v) => v == null ? '—' : v.toFixed(3),                     direction: 'higher' },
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

  // Per-stat × per-quarter league rank, computed inline from the 30-team
  // dataset we already fetched. ranks[statId][quarter] = {map, neutral}.
  // Direction: higher→desc sort; lower→asc (lowest DEF = rank 1); neutral
  // still ranks but the UI uses a gray pill so there's no good/bad implication.
  const ranks = useMemo(() => {
    if (!data?.teams) return {}
    const out = {}
    for (const row of STAT_ROWS) {
      out[row.id] = {}
      for (const q of QUARTERS) {
        const entries = Object.entries(data.teams)
          .map(([tid, t]) => ({ tid, v: t.quarters?.[q]?.[row.id] }))
          .filter((e) => e.v != null)
        entries.sort((a, b) =>
          row.direction === 'lower' ? a.v - b.v : b.v - a.v
        )
        const map = {}
        entries.forEach((e, i) => { map[e.tid] = { rank: i + 1, total: entries.length } })
        out[row.id][q] = { map, neutral: row.direction === 'neutral' }
      }
    }
    return out
  }, [data])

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
                  const rankInfo = ranks[row.id]?.[q]?.map?.[String(teamId)]
                  const neutral = ranks[row.id]?.[q]?.neutral
                  const pillClass = val == null
                    ? ''
                    : neutral
                      ? 'ts-value-mid'
                      : rankClass(rankInfo?.rank, rankInfo?.total)
                  return (
                    <td key={q}>
                      <span className={`splits-pill ${pillClass}`}>{row.fmt(val)}</span>
                      {rankInfo && (
                        <span className="splits-rank-badge">#{rankInfo.rank}</span>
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

// Rank thresholds scale with the pool size so OT (fewer teams with data)
// still produces sensible buckets. Top third = good, bottom third = bad.
function rankClass(rank, total) {
  if (!rank || !total) return ''
  const pct = rank / total
  if (pct <= 0.33) return 'ts-value-good'
  if (pct >= 0.67) return 'ts-value-bad'
  return 'ts-value-mid'
}
