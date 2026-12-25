/**
 * TeamPowerRatingsChart — league-wide ELO line chart for all 30 teams.
 *
 * Opened Dec 14, 2026 as the third of Session 4's four widgets (see
 * claude/handoff-dec14-session4-widgets.md). Reads
 * app/public/team_elo_history-<SEASON>.json, which Session 2's
 * pipeline/compute_team_elo.py pre-writes daily — no client-side ELO
 * compute, unlike RollingPowerRating.jsx on team pages.
 *
 * Reading the chart:
 *   - X-axis: calendar date, from first game of the season to present.
 *   - Y-axis: ELO (zero-sum around 1500).
 *   - 30 lines, each in the team's primary color (lib/teamColors.js).
 *   - Each team's logo sits at the right end of its line as a built-in legend.
 *   - Faint horizontal reference at ELO 1500.
 *   - Hover: highlight the line nearest the cursor; tooltip for that team only.
 *   - Click a line or its end-logo: navigate to /:tricode.
 *   - Active team (localStorage picker breadcrumb): bold line, drawn on top.
 */
import { useEffect, useMemo, useState } from 'react'
import { useNavigate, Link } from 'react-router-dom'
import useHasHover from '../lib/useHasHover'
import {
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip,
  ReferenceLine, ResponsiveContainer,
} from 'recharts'
import { useActiveTeam } from '../contexts/TeamContext'
import { colorFor } from '../lib/teamColors'

const LOGO_BASE = 'https://cdn.nba.com/logos/nba/'
const logoUrl = (teamId) => `${LOGO_BASE}${teamId}/primary/L/logo.svg`
const BASE_RATING = 1500

export default function TeamPowerRatingsChart({ season }) {
  const navigate = useNavigate()
  const { activeTricode } = useActiveTeam()
  const hasHover = useHasHover()
  const [elo, setElo] = useState(null)
  const [hovered, setHovered] = useState(null)   // tricode of the line being hovered
  const [selectedTri, setSelectedTri] = useState(null)  // tap-pinned team on touch
  const [error, setError] = useState(null)

  useEffect(() => {
    if (!season) return
    setElo(null)
    setError(null)
    fetch(`/team_elo_history-${season}.json`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error('not available'))))
      .then(setElo)
      .catch((e) => setError(e.message))
  }, [season])

  // Reshape the per-team history into a wide dataset: one row per date, one
  // column per tricode. Carry-forward each team's ELO across dates it didn't
  // play so the line stays continuous. Also compute each team's last-game
  // date (used to place the logo at the right end of its line).
  const { rows, tricodes, teamIdFor, lastDateFor } = useMemo(() => {
    if (!elo) return { rows: [], tricodes: [], teamIdFor: {}, lastDateFor: {} }
    const ratings = elo.ratings_by_team || {}
    const tricodeLookup = elo.tricodes || {}
    const teamIds = Object.keys(ratings)
    const tris = teamIds.map((id) => tricodeLookup[id]).filter(Boolean).sort()
    const idByTri = {}
    teamIds.forEach((id) => { idByTri[tricodeLookup[id]] = Number(id) })

    // Collect every unique game-date across all teams.
    const dateSet = new Set()
    teamIds.forEach((id) => {
      ratings[id].forEach((g) => dateSet.add(g.date))
    })
    const dates = Array.from(dateSet).sort()

    // For each team, build a date→elo_after map, then walk dates in order and
    // carry forward the last-seen value.
    const lastDate = {}
    const perTeam = {}
    teamIds.forEach((id) => {
      const tri = tricodeLookup[id]
      const byDate = {}
      ratings[id].forEach((g) => { byDate[g.date] = g.elo_after })
      const team = {}
      let last = null
      dates.forEach((d) => {
        if (byDate[d] != null) last = byDate[d]
        team[d] = last
      })
      perTeam[tri] = team
      // Last date this team actually played (not carry-forward).
      const played = ratings[id]
      lastDate[tri] = played.length > 0 ? played[played.length - 1].date : null
    })

    const rows = dates.map((d) => {
      const row = { date: d }
      tris.forEach((tri) => { row[tri] = perTeam[tri][d] })
      return row
    })

    return { rows, tricodes: tris, teamIdFor: idByTri, lastDateFor: lastDate }
  }, [elo])

  if (error) {
    return (
      <div className="team-power-ratings">
        <h3 className="widget-title">Team Power Ratings</h3>
        <p className="widget-empty">Power ratings unavailable.</p>
      </div>
    )
  }
  if (!elo || rows.length === 0) {
    return (
      <div className="team-power-ratings">
        <h3 className="widget-title">Team Power Ratings</h3>
        <p className="widget-empty">Loading…</p>
      </div>
    )
  }

  // Render-time helpers. These need access to component scope (hovered,
  // activeTricode, lastDateFor, teamIdFor) so they live inside the function.
  const LogoAtEnd = (tri) => (props) => {
    const { cx, cy, payload } = props
    if (payload?.date !== lastDateFor[tri]) return null
    const size = tri === activeTricode ? 22 : 18
    return (
      <image
        href={logoUrl(teamIdFor[tri])}
        x={cx - size / 2}
        y={cy - size / 2}
        width={size}
        height={size}
        style={{ cursor: 'pointer' }}
        onClick={() => {
          if (hasHover) navigate(`/${tri}`)
          else setSelectedTri(tri)
        }}
      />
    )
  }

  // Draw inactive lines first, hovered/active last so they render on top.
  const orderedTricodes = [...tricodes].sort((a, b) => {
    const activeA = a === activeTricode ? 2 : 0
    const activeB = b === activeTricode ? 2 : 0
    const hoverA = a === hovered ? 1 : 0
    const hoverB = b === hovered ? 1 : 0
    return (activeA + hoverA) - (activeB + hoverB)
  })

  return (
    <div className="team-power-ratings">
      <h3 className="widget-title">Team Power Ratings</h3>
      <p className="widget-sub">538-style ELO · all 30 teams</p>
      <div className="team-power-ratings-chart">
        <ResponsiveContainer width="100%" height={340}>
          <LineChart
            data={rows}
            margin={{ top: 16, right: 36, bottom: 28, left: 8 }}
            onMouseLeave={() => setHovered(null)}
          >
            <CartesianGrid stroke="var(--border)" strokeOpacity={0.6} vertical={false} />
            <XAxis
              dataKey="date"
              tick={{ fill: 'var(--text-dim)', fontSize: 11 }}
              tickFormatter={shortMonthDay}
              minTickGap={32}
            />
            <YAxis
              tick={{ fill: 'var(--text-dim)', fontSize: 11 }}
              domain={['dataMin - 10', 'dataMax + 10']}
            />
            <ReferenceLine
              y={BASE_RATING}
              stroke="var(--text)"
              strokeOpacity={0.25}
              strokeDasharray="3 4"
              label={{ value: 'Avg', position: 'right', fill: 'var(--text-dim)', fontSize: 10 }}
            />
            <Tooltip content={<EloTooltip hovered={hovered} />} cursor={{ stroke: 'var(--border)' }} />
            {orderedTricodes.map((tri) => {
              const isActive = tri === activeTricode
              const isHovered = tri === hovered
              const foregrounded = isActive || isHovered
              return (
                <Line
                  key={tri}
                  type="monotone"
                  dataKey={tri}
                  stroke={colorFor(teamIdFor[tri]) || '#888'}
                  strokeOpacity={foregrounded ? 1 : 0.4}
                  strokeWidth={foregrounded ? 2.5 : 1.25}
                  dot={LogoAtEnd(tri)}
                  activeDot={{
                    r: 4,
                    onMouseEnter: () => setHovered(tri),
                    onClick: () => {
                      if (hasHover) navigate(`/${tri}`)
                      else setSelectedTri(tri)
                    },
                    style: { cursor: 'pointer' },
                  }}
                  isAnimationActive={false}
                />
              )
            })}
          </LineChart>
        </ResponsiveContainer>
      </div>
      {/* Touch-device detail card — same pattern as TeamEfficiencyMap.
          Tap a team's line/logo to pin a selection; explicit link
          navigates to the team page. */}
      {!hasHover && selectedTri && elo && (() => {
        const selectedId = teamIdFor[selectedTri]
        const latest = elo?.data?.length ? elo.data[elo.data.length - 1][selectedTri] : null
        return (
          <div className="tem-touch-card">
            <div className="tem-touch-card-head">
              <img src={logoUrl(selectedId)} alt="" className="tem-touch-card-logo" />
              <div className="tem-touch-card-title">{selectedTri}</div>
              <button
                type="button"
                className="tem-touch-card-close"
                onClick={() => setSelectedTri(null)}
                aria-label="Close"
              >×</button>
            </div>
            {latest != null && (
              <div className="tem-tooltip-row"><span>Current ELO</span><span>{Math.round(latest)}</span></div>
            )}
            <Link to={`/${selectedTri}`} className="tem-touch-card-link">
              View {selectedTri} →
            </Link>
          </div>
        )
      })()}
    </div>
  )
}

function shortMonthDay(d) {
  // "2026-10-21" → "Oct 21". Keep it short so the axis doesn't get crowded.
  const dt = new Date(d)
  if (isNaN(dt)) return d
  return dt.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
}

function EloTooltip({ active, payload, label, hovered }) {
  if (!active || !payload || payload.length === 0) return null
  // If a specific team's line is being hovered, show just that one.
  // Otherwise show the one closest in value to the cursor (payload[0]).
  const row = hovered
    ? payload.find((p) => p.dataKey === hovered) || payload[0]
    : payload[0]
  if (row?.value == null) return null
  return (
    <div className="tem-tooltip">
      <div className="tem-tooltip-title">
        {row.dataKey} <span className="tem-tooltip-record">({shortMonthDay(label)})</span>
      </div>
      <div className="tem-tooltip-row">
        <span>ELO</span><span>{Math.round(row.value)}</span>
      </div>
    </div>
  )
}
