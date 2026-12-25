import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

/**
 * TeamClutchCard — team-level clutch summary widget for TeamHomePage.
 * Phase 2 ship 3 UI landing of claude/pbp-pipeline-plan.md.
 *
 * Reads app/public/team_clutch-<SEASON>.json (produced by
 * pipeline/transform_pbp_team_clutch.py), extracts the active team's
 * entry, and renders a compact card:
 *   - Headline: NET rating + "#N of 30" league rank badge
 *   - Record: clutch W-L (games where the team hit the clutch window)
 *   - Small table: OFF / DEF / Pace
 *   - Link: "See clutch lineups →" routing to the Lineups tab
 *   - Footer: clutch definition
 *
 * Deliberately NO percentile coloring in v1 — just raw values + rank
 * (keeps the widget visually quiet). Note from Dec 25 scoping: we may
 * add percentile coloring later once the rank-vs-color mapping feels right.
 */
export default function TeamClutchCard({ teamId, teamName, season, tricode }) {
  const [state, setState] = useState({ loading: true, data: null, error: null })

  useEffect(() => {
    let cancelled = false
    setState({ loading: true, data: null, error: null })
    fetch(`/team_clutch-${season}.json`)
      .then(async (r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        const text = await r.text()
        try { return JSON.parse(text) } catch { throw new Error('NOT_AVAILABLE') }
      })
      .then((d) => { if (!cancelled) setState({ loading: false, data: d, error: null }) })
      .catch((e) => { if (!cancelled) setState({ loading: false, data: null, error: e.message }) })
    return () => { cancelled = true }
  }, [teamId, season])

  if (state.loading) return (
    <div className="tcc-card">
      <span className="tcc-eyebrow">Clutch</span>
      <p className="tcc-empty">Loading…</p>
    </div>
  )
  if (state.error) return (
    <div className="tcc-card">
      <span className="tcc-eyebrow">Clutch</span>
      <p className="tcc-empty">Clutch stats aren't available yet.</p>
    </div>
  )

  const t = state.data.teams[String(teamId)]
  if (!t || t.clutch_games === 0) return (
    <div className="tcc-card">
      <span className="tcc-eyebrow">Clutch</span>
      <p className="tcc-empty">No clutch minutes yet this season.</p>
    </div>
  )

  const netClass = t.net_rtg > 0 ? 'tcc-net-good' : t.net_rtg < 0 ? 'tcc-net-bad' : ''
  const signedNet = t.net_rtg == null ? '—' : (t.net_rtg > 0 ? '+' : '') + t.net_rtg.toFixed(1)

  return (
    <div className="tcc-card">
      <header className="tcc-head">
        <span className="tcc-eyebrow">Clutch</span>
        <h2 className="tcc-title">Clutch Rating</h2>
      </header>

      <div className="tcc-headline">
        <span className={`tcc-net ${netClass}`}>{signedNet}</span>
        <span className="tcc-rank">#{t.net_rank} of 30</span>
      </div>

      <div className="tcc-record">
        <span className="tcc-record-val">{t.clutch_wins}–{t.clutch_losses}</span>
        <span className="tcc-record-label">in {t.clutch_games} clutch games</span>
      </div>

      <table className="tcc-table">
        <tbody>
          <tr><td>OFF</td><td>{t.off_rtg == null ? '—' : t.off_rtg.toFixed(1)}</td></tr>
          <tr><td>DEF</td><td>{t.def_rtg == null ? '—' : t.def_rtg.toFixed(1)}</td></tr>
          <tr><td>Pace</td><td>{t.pace == null ? '—' : t.pace.toFixed(1)}</td></tr>
        </tbody>
      </table>

      <Link to={tricode ? `/${tricode}/lineups?section=clutch` : '/lineups'} className="tcc-link">See clutch lineups →</Link>

      <p className="tcc-footer">Last 5:00 of Q4/OT, margin within 5 points.</p>
    </div>
  )
}
