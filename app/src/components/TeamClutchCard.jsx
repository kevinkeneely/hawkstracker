import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import DotPlot from './DotPlot'

/**
 * TeamClutchCard — team-level clutch summary widget for TeamHomePage.
 * Phase 2 ship 3 UI landing of claude/pbp-pipeline-plan.md.
 *
 * Reads app/public/team_clutch-<SEASON>.json and renders a compact card:
 *   - Headline: NET rating + "#N of 30" league rank badge (centered)
 *   - Record: clutch W-L (centered)
 *   - Percentile bars: OFF / DEF (colored red→mid→blue vs league), Pace (plain)
 *   - Link: "See clutch lineups →" routing to /{tricode}/lineups?section=clutch
 *   - Footer: clutch definition
 *
 * Dec 25, 2026: added percentile bar treatment to OFF + DEF rows,
 * matching the PlayerProfile .pctile-bar-row component. Pace stays
 * uncolored — it's descriptive, not evaluative (fast vs slow in clutch
 * time isn't inherently good or bad). Percentiles computed inline from
 * all 30 teams in the same file, so no extra fetch.
 */
export default function TeamClutchCard({ teamId, teamName, season, tricode, standings }) {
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

  // Compute percentiles (0..1) for OFF and DEF across all 30 teams.
  // Using rank-based percentiles (fraction of teams a given team is better
  // than) — more stable than value-based when distributions cluster, and
  // matches how PlayerStatsTable derives its pctile cells. For OFF, higher
  // rating = higher percentile; for DEF, the invert flag flips the color
  // scale so a LOW DEF rating (elite) gets the "good" (red) end.
  const pctiles = useMemo(() => {
    if (!state.data?.teams) return { off: null, def: null }
    const teams = Object.values(state.data.teams).filter(
      (t) => t.clutch_games > 0 && t.off_rtg != null && t.def_rtg != null
    )
    if (teams.length === 0) return { off: null, def: null }
    const me = state.data.teams[String(teamId)]
    if (!me) return { off: null, def: null }

    // rank percentile = count below / (n - 1), so best = 1.0, worst = 0.0
    const rank = (val, key) => {
      const sorted = teams.map((t) => t[key]).sort((a, b) => a - b)
      const below = sorted.filter((v) => v < val).length
      return teams.length > 1 ? below / (teams.length - 1) : 0.5
    }
    return {
      off: rank(me.off_rtg, 'off_rtg'),
      // For DEF, LOWER is better — compute as rank among (-def_rtg) so a
      // team with the lowest DEF gets pctile=1.0 (elite).
      def: 1 - rank(me.def_rtg, 'def_rtg'),
    }
  }, [state.data, teamId])

  // Pace distribution — build dot-plot inputs from all 30 teams' clutch
  // pace. Ranked 1 = fastest, 30 = slowest (standard basketball convention).
  // Uses the standings prop to resolve team_id → display name for the
  // DotPlot tooltips; falls back to the id as the name if standings is
  // missing (keeps the card usable without that prop).
  const paceData = useMemo(() => {
    if (!state.data?.teams) return { values: [], rank: null }
    const nameFor = (id) => {
      if (!standings) return String(id)
      const all = [...(standings.east || []), ...(standings.west || [])]
      const row = all.find((t) => String(t.team_id) === String(id))
      return row?.name || row?.abbr || String(id)
    }
    const values = Object.entries(state.data.teams)
      .filter(([, t]) => t.clutch_games > 0 && t.pace != null)
      .map(([id, t]) => ({ id: String(id), name: nameFor(id), value: t.pace }))
    // Rank 1 = fastest; sort desc by pace
    const sorted = [...values].sort((a, b) => b.value - a.value)
    const rank = sorted.findIndex((v) => v.id === String(teamId)) + 1
    return { values, rank: rank || null }
  }, [state.data, teamId, standings])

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

      {/* Percentile bars for OFF + DEF, plain row for Pace. Reuses the
          .pctile-bar-* classes from PlayerProfile so colors match. */}
      <div className="tcc-bars pctile-bars">
        <PctileBarRow label="OFF" value={fmt(t.off_rtg)} pctile={pctiles.off} />
        <PctileBarRow label="DEF" value={fmt(t.def_rtg)} pctile={pctiles.def} />
        {/* Pace row: label | dot-plot distribution | value — all on one row,
            matching the OFF/DEF layout. Pace isn't good/bad, so we show
            WHERE the team sits in the league distribution instead of
            coloring it on a scale. The DotPlot sits in the same grid cell
            the bar track uses for OFF/DEF. */}
        <div className="pctile-bar-row tcc-pace-row">
          <div className="pctile-bar-label">Pace</div>
          <div className="tcc-pace-dotplot">
            {paceData.values.length > 0 ? (
              <DotPlot
                values={paceData.values}
                hawksId={String(teamId)}
                hawksRank={paceData.rank}
                format={(v) => v.toFixed(1)}
              />
            ) : null}
          </div>
          <div className="pctile-bar-value">{fmt(t.pace)}</div>
        </div>
      </div>

      {tricode ? (
        <Link to={`/${tricode}/lineups?section=clutch`} className="tcc-link">See clutch lineups →</Link>
      ) : (
        <Link to="/lineups" className="tcc-link">See clutch lineups →</Link>
      )}

      <p className="tcc-footer">Last 5:00 of Q4/OT, margin within 5 points.</p>
    </div>
  )
}

function fmt(v) { return v == null ? '—' : v.toFixed(1) }

function PctileBarRow({ label, value, pctile }) {
  const bg = colorForPctile(pctile)
  const widthPct = pctile == null ? 0 : pctile * 100
  const dotLabel = pctile == null ? '—' : Math.round(pctile * 100)
  return (
    <div className="pctile-bar-row">
      <div className="pctile-bar-label">{label}</div>
      <div className="pctile-bar-track">
        <div className="pctile-bar-fill" style={{ width: `${widthPct}%`, backgroundColor: bg }} />
        {pctile != null && (
          <div className="pctile-bar-dot" style={{ left: `${widthPct}%`, backgroundColor: bg }}>
            {dotLabel}
          </div>
        )}
      </div>
      <div className="pctile-bar-value">{value}</div>
    </div>
  )
}

function colorForPctile(pctile) {
  if (pctile == null) return 'transparent'
  const BLUE = [63, 81, 181]
  const MID  = [138, 130, 144]
  const RED  = [200, 16, 46]
  const [r1, g1, b1] = pctile <= 0.5 ? BLUE : MID
  const [r2, g2, b2] = pctile <= 0.5 ? MID  : RED
  const t = pctile <= 0.5 ? pctile * 2 : (pctile - 0.5) * 2
  const r = Math.round(r1 + (r2 - r1) * t)
  const g = Math.round(g1 + (g2 - g1) * t)
  const b = Math.round(b1 + (b2 - b1) * t)
  return `rgb(${r}, ${g}, ${b})`
}
