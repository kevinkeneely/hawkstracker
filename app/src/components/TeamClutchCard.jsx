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
 *   - Distribution rows (OFF / DEF / Pace): label + 30-team DotPlot with
 *     this team's dot highlighted, plus a pill-colored value matching
 *     TeamStats' rank-pill treatment (green=top10, gray=mid, red=bottom10).
 *   - Link: "See clutch lineups →" routing to /{tricode}/lineups?section=clutch
 *   - Footer: clutch definition
 *
 * Dec 25, 2026: converted OFF and DEF rows from percentile bars to dot
 * plots (same component as Pace) for visual consistency across the card.
 * DotPlot's highlighted dot is always the brand red circle — the per-stat
 * goodness signal is now carried by the value pill, not the dot color.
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

  // Per-stat distribution + rank. Builds a {values, rank} pair for each
  // of OFF / DEF / Pace: values is the [{id, name, value}] array the
  // DotPlot expects; rank is this team's 1-indexed position where
  //   OFF: 1 = highest OFF rtg (good)
  //   DEF: 1 = LOWEST DEF rtg (good — invert via desc sort on -value)
  //   PACE: 1 = fastest (no good/bad connotation, just position)
  // Uses standings to look up team names for the DotPlot hover tooltips.
  const dists = useMemo(() => {
    if (!state.data?.teams) return null
    const nameFor = (id) => {
      if (!standings) return String(id)
      const all = [...(standings.east || []), ...(standings.west || [])]
      const row = all.find((t) => String(t.team_id) === String(id))
      return row?.name || row?.abbr || String(id)
    }
    const build = (field, lowerIsBetter = false) => {
      const values = Object.entries(state.data.teams)
        .filter(([, t]) => t.clutch_games > 0 && t[field] != null)
        .map(([id, t]) => ({ id: String(id), name: nameFor(id), value: t[field] }))
      // Rank 1 = best: for OFF/Pace that's max first, for DEF that's min first
      const sorted = [...values].sort((a, b) =>
        lowerIsBetter ? a.value - b.value : b.value - a.value
      )
      const rank = sorted.findIndex((v) => v.id === String(teamId)) + 1
      return { values, rank: rank || null }
    }
    return {
      off:  build('off_rtg'),
      def:  build('def_rtg', true),   // lower def rtg = better
      pace: build('pace'),
    }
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

      {/* Distribution rows — all three stats use the same DotPlot component
          so the visual vocabulary is uniform. Per-stat goodness is carried
          by the value pill class (green/gray/red) via rankTextClass().
          Pace stays neutral (always mid) because fast/slow isn't a value
          judgment in clutch time. */}
      {dists && (
        <div className="tcc-dists">
          <DistRow label="OFF" value={fmt(t.off_rtg)} data={dists.off}  teamId={teamId} rankClass={rankTextClass(dists.off.rank)} />
          <DistRow label="DEF" value={fmt(t.def_rtg)} data={dists.def}  teamId={teamId} rankClass={rankTextClass(dists.def.rank)} />
          <DistRow label="Pace" value={fmt(t.pace)}   data={dists.pace} teamId={teamId} rankClass="ts-value-mid" />
        </div>
      )}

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

// Mirror of rankClass() from TeamStats.jsx / HeaderStats.jsx so the pill
// colors on the Clutch card values match the rest of the site exactly.
function rankTextClass(rank) {
  if (rank == null) return ''
  if (rank <= 10) return 'ts-value-good'
  if (rank >= 21) return 'ts-value-bad'
  return 'ts-value-mid'
}

function DistRow({ label, value, data, teamId, rankClass }) {
  return (
    <div className="tcc-dist-row">
      <div className="tcc-dist-label">{label}</div>
      <div className="tcc-dist-plot">
        {data && data.values.length > 0 && (
          <DotPlot
            values={data.values}
            hawksId={String(teamId)}
            hawksRank={data.rank}
            format={(v) => v.toFixed(1)}
          />
        )}
      </div>
      <div className={`tcc-dist-value ${rankClass}`}>{value}</div>
    </div>
  )
}
