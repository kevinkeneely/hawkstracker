/**
 * TeamEfficiencyMap — scatter of Off Rtg (x) vs Def Rtg (y) for all 30 teams.
 *
 * Opened Dec 14, 2026 as the second of Session 4's four widgets (see
 * claude/handoff-dec14-session4-widgets.md).
 *
 * Reading the chart:
 *   - X-axis: Off Rtg. Right = scores more efficiently.
 *   - Y-axis: Def Rtg, REVERSED. Up = allows fewer points per 100 possessions.
 *   - Faint dashed reference lines at league-average Off/Def divide the
 *     chart into four quadrants. Upper-right (good O + good D) is labeled
 *     "Elite"; lower-left (bad O + bad D) is labeled "Rough". The other
 *     two quadrants read naturally from position without labels.
 *   - Each dot is the team's primary logo. Hover shows a tooltip with the
 *     team name and all three ratings. Click navigates to /:tricode.
 *   - Active team (from localStorage, picker breadcrumb) gets a slightly
 *     larger logo for visual anchoring.
 */
import { useMemo, useState } from 'react'
import { useNavigate, Link } from 'react-router-dom'
import useHasHover from '../lib/useHasHover'
import {
  ScatterChart, Scatter, XAxis, YAxis, CartesianGrid, Tooltip,
  ReferenceLine, ReferenceArea, ResponsiveContainer,
} from 'recharts'
import { useActiveTeam } from '../contexts/TeamContext'

const LOGO_BASE = 'https://cdn.nba.com/logos/nba/'
const logoUrl = (teamId) => `${LOGO_BASE}${teamId}/primary/L/logo.svg`

export default function TeamEfficiencyMap({ teamData }) {
  const navigate = useNavigate()
  const { activeTricode } = useActiveTeam()
  const hasHover = useHasHover()
  // On touch devices, logo taps pin a team to show a detail card below the
  // chart instead of immediately navigating. Lets users explore the map.
  const [selectedTeam, setSelectedTeam] = useState(null)

  // Build chart data + league averages from the 30 teams.
  const { data, avgOff, avgDef, xDomain, yDomain } = useMemo(() => {
    const teams = teamData?.teams || []
    if (teams.length === 0) {
      return { data: [], avgOff: 0, avgDef: 0, xDomain: [100, 125], yDomain: [100, 125] }
    }
    const rows = teams.map((t) => ({
      team_id: t.id,
      tricode: t.abbr,
      name: t.name,
      off: t.off_rating,
      def: t.def_rating,
      net: t.net_rating,
      w: t.w,
      l: t.l,
    }))
    const avgOff = rows.reduce((s, r) => s + r.off, 0) / rows.length
    const avgDef = rows.reduce((s, r) => s + r.def, 0) / rows.length
    // Give the axes a bit of padding past the data extremes so logos don't clip.
    const pad = 2
    const xs = rows.map((r) => r.off)
    const ys = rows.map((r) => r.def)
    return {
      data: rows,
      avgOff,
      avgDef,
      xDomain: [Math.floor(Math.min(...xs) - pad), Math.ceil(Math.max(...xs) + pad)],
      yDomain: [Math.floor(Math.min(...ys) - pad), Math.ceil(Math.max(...ys) + pad)],
    }
  }, [teamData])

  if (data.length === 0) {
    return (
      <div className="team-efficiency-map">
        <h3 className="widget-title">Team Efficiency Map</h3>
        <p className="widget-empty">Loading team data…</p>
      </div>
    )
  }

  // Custom dot shape — SVG <image> renders the logo inside the recharts canvas.
  // Active team gets a bigger logo for breadcrumb emphasis.
  const LogoDot = (props) => {
    const { cx, cy, payload } = props
    const isActive = payload.tricode === activeTricode
    const size = isActive ? 32 : 24
    return (
      <image
        href={logoUrl(payload.team_id)}
        x={cx - size / 2}
        y={cy - size / 2}
        width={size}
        height={size}
        style={{ cursor: 'pointer' }}
        onClick={() => {
          if (hasHover) navigate(`/${payload.tricode}`)
          else setSelectedTeam(payload)
        }}
      />
    )
  }

  return (
    <div className="team-efficiency-map">
      <h3 className="widget-title">Team Efficiency Map</h3>
      <p className="widget-sub">Off Rtg vs Def Rtg · all 30 teams</p>
      <div className="team-efficiency-map-chart">
        <ResponsiveContainer width="100%" height={340}>
          <ScatterChart margin={{ top: 24, right: 12, bottom: 40, left: 12 }}>
            <CartesianGrid stroke="var(--border)" strokeOpacity={0.6} />
            <XAxis
              type="number"
              dataKey="off"
              domain={xDomain}
              tick={{ fill: 'var(--text-dim)', fontSize: 11 }}
              label={{
                value: 'Offensive Rating →',
                position: 'insideBottom',
                offset: -24,
                fill: 'var(--text-dim)',
                fontSize: 12,
              }}
            />
            <YAxis
              type="number"
              dataKey="def"
              domain={yDomain}
              reversed
              tick={{ fill: 'var(--text-dim)', fontSize: 11 }}
              label={{
                value: '← Defensive Rating',
                angle: -90,
                position: 'insideLeft',
                offset: 10,
                fill: 'var(--text-dim)',
                fontSize: 12,
              }}
            />
            {/* Dec 23, 2026: green tint on the ELITE quadrant (high ORtg + low
                DRtg; Y axis is reversed so visually upper-right) and red tint
                on the ROUGH quadrant (low ORtg + high DRtg; visually lower-
                left). Reuses existing --rank-good-bg / --rank-bad-bg CSS
                vars so both dark and light themes get the right alpha.
                Placed BEFORE the ReferenceLines so the dashed averages
                render on top of the tints. */}
            <ReferenceArea
              x1={avgOff} x2={xDomain[1]}
              y1={yDomain[0]} y2={avgDef}
              fill="rgba(76, 175, 80, 0.18)" stroke="none"  /* match PointDifferentialChart green */
              ifOverflow="hidden"
            />
            <ReferenceArea
              x1={xDomain[0]} x2={avgOff}
              y1={avgDef} y2={yDomain[1]}
              fill="rgba(200, 16, 46, 0.18)" stroke="none"  /* match PointDifferentialChart red */
              ifOverflow="hidden"
            />
            {/* League-average reference lines carve the chart into four quadrants. */}
            <ReferenceLine
              x={avgOff}
              stroke="var(--text)" strokeOpacity={0.35}
              strokeDasharray="4 4"
              ifOverflow="extendDomain"
            />
            <ReferenceLine
              y={avgDef}
              stroke="var(--text)" strokeOpacity={0.35}
              strokeDasharray="4 4"
              ifOverflow="extendDomain"
            />
            <Tooltip
              cursor={{ strokeDasharray: '3 3', stroke: 'var(--border)' }}
              content={<EfficiencyTooltip />}
            />
            <Scatter data={data} shape={LogoDot} isAnimationActive={false} />
          </ScatterChart>
        </ResponsiveContainer>
        {/* Quadrant corner labels — positioned absolutely over the chart container.
            Only two labeled per Kevin's call: upper-right Elite, lower-left Rough. */}
        <div className="tem-corner tem-corner-tr">Elite</div>
        <div className="tem-corner tem-corner-bl">Rough</div>
      </div>
      {/* Touch-device detail card — only rendered when a logo was tapped.
          Shows the same stats as the hover tooltip plus an explicit link
          to the team page, so tap-to-explore and tap-to-navigate are
          separate actions. */}
      {!hasHover && selectedTeam && (
        <div className="tem-touch-card">
          <div className="tem-touch-card-head">
            <img src={logoUrl(selectedTeam.team_id)} alt="" className="tem-touch-card-logo" />
            <div className="tem-touch-card-title">
              {selectedTeam.name} <span className="tem-tooltip-record">({selectedTeam.w}-{selectedTeam.l})</span>
            </div>
            <button
              type="button"
              className="tem-touch-card-close"
              onClick={() => setSelectedTeam(null)}
              aria-label="Close"
            >×</button>
          </div>
          <div className="tem-tooltip-row"><span>Off Rtg</span><span>{selectedTeam.off.toFixed(1)}</span></div>
          <div className="tem-tooltip-row"><span>Def Rtg</span><span>{selectedTeam.def.toFixed(1)}</span></div>
          <div className="tem-tooltip-row"><span>Net Rtg</span><span>{selectedTeam.net > 0 ? '+' : ''}{selectedTeam.net.toFixed(1)}</span></div>
          <Link to={`/${selectedTeam.tricode}`} className="tem-touch-card-link">
            View {selectedTeam.tricode} →
          </Link>
        </div>
      )}
    </div>
  )
}

function EfficiencyTooltip({ active, payload }) {
  if (!active || !payload || payload.length === 0) return null
  const r = payload[0].payload
  return (
    <div className="tem-tooltip">
      <div className="tem-tooltip-title">{r.name} <span className="tem-tooltip-record">({r.w}-{r.l})</span></div>
      <div className="tem-tooltip-row"><span>Off Rtg</span><span>{r.off.toFixed(1)}</span></div>
      <div className="tem-tooltip-row"><span>Def Rtg</span><span>{r.def.toFixed(1)}</span></div>
      <div className="tem-tooltip-row"><span>Net Rtg</span><span>{r.net > 0 ? '+' : ''}{r.net.toFixed(1)}</span></div>
    </div>
  )
}
