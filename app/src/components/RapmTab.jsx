import { Fragment, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ResponsiveContainer, LineChart, Line, XAxis, YAxis,
  CartesianGrid, Tooltip, ReferenceLine,
} from 'recharts'

/**
 * RAPM tab — shown on the Player Stats page (all Hawks) and on each
 * player profile (one player). Defaults to a 2-column table (1yr / 3yr
 * total RAPM); click a player row to reveal Off / Def / Tot sub-rows.
 *
 * Each value cell shows `value (Xp)` with a percentile-colored background.
 * Percentiles are pre-computed by pipeline/compute_rapm.py against the
 * full qualifying league pool (≥500 poss in window) and stored on
 * player.rapm. See claude/engelmann-integration-plan.md for provenance.
 *
 * Pattern of player.rapm (optional — falls back to "—" when missing):
 *   player.rapm = {
 *     "1yr": { off, def, total, off_pctile, def_pctile, total_pctile, poss },
 *     "3yr": { off, def, total, off_pctile, def_pctile, total_pctile, poss },
 *   }
 */
export default function RapmTab({ players, singlePlayer = false }) {
  // Multiple rows can be expanded simultaneously; useful for comparing
  // two players' Off/Def breakdowns on a wide screen. Set is keyed by
  // player.id. In single-player mode we default-expand that one player.
  const defaultExpanded = singlePlayer && players.length === 1
    ? new Set([players[0].id])
    : new Set()
  const [expanded, setExpanded] = useState(defaultExpanded)

  function toggle(id) {
    setExpanded((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  // Sort by 3yr total descending (more stable than 1yr); players with no
  // 3yr data (e.g. a rookie whose window is just 2026-27) go last.
  const sorted = [...players].sort((a, b) => {
    const at = a.rapm?.['3yr']?.total
    const bt = b.rapm?.['3yr']?.total
    if (at == null && bt == null) return 0
    if (at == null) return 1
    if (bt == null) return -1
    return bt - at
  })

  return (
    <div className="rapm-tab">
      <div className="rapm-intro">
        <p>
          <strong>Regularized Adjusted Plus-Minus.</strong> Ridge regression over
          possession-level lineup data isolates each player's offensive and
          defensive impact per 100 possessions, controlling for teammates
          and opponents. Positive = good offense / good defense.
        </p>
        <p className="rapm-intro-hint">
          Click any row to see the Off / Def breakdown.
        </p>
      </div>

      <div className="pctile-legend">
        <div className="pctile-legend-gradient">
          <div className="pctile-legend-bar" aria-hidden="true"></div>
          <div className="pctile-legend-labels">
            <span className="pctile-legend-label">Worst</span>
            <span className="pctile-legend-label">League avg</span>
            <span className="pctile-legend-label">Best</span>
          </div>
        </div>
        <div className="pctile-legend-note">
          <span className="pctile-legend-num-highlight">Number</span> in parentheses is the player's league-wide percentile rank (0-100). Higher = better.
        </div>
      </div>

      {singlePlayer && players[0]?.rapm_history && (
        <CareerHistory history={players[0].rapm_history} />
      )}

      <div className="rapm-table-wrap">
        <table className="rapm-table">
          <thead>
            <tr>
              {!singlePlayer && <th className="rapm-col-rank">#</th>}
              <th className="rapm-col-name">Player</th>
              <th className="rapm-col-val">1-Year RAPM</th>
              <th className="rapm-col-val">3-Year RAPM</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((player, i) => {
              const r1 = player.rapm?.['1yr']
              const r3 = player.rapm?.['3yr']
              const isOpen = expanded.has(player.id)
              return (
                <Fragment key={player.id}>
                  <tr
                    className={`rapm-row ${isOpen ? 'is-open' : ''}`}
                    onClick={() => toggle(player.id)}
                  >
                    {!singlePlayer && <td className="rapm-col-rank">{i + 1}</td>}
                    <td className="rapm-col-name">
                      {/* Dec 1: wrapped in Link. onClick stopPropagation
                          keeps the row-expand toggle from firing when the
                          player name is clicked. */}
                      <Link
                        to={`/players/${player.id}`}
                        className="leader-player-link"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {player.name}
                      </Link>
                    </td>
                    <td>{rapmCell(r1?.total, r1?.total_pctile)}</td>
                    <td>{rapmCell(r3?.total, r3?.total_pctile)}</td>
                  </tr>
                  {isOpen && (
                    <>
                      <tr className="rapm-sub-row">
                        {!singlePlayer && <td className="rapm-col-rank" aria-hidden="true"></td>}
                        <td className="rapm-sub-label">Off</td>
                        <td>{rapmCell(r1?.off, r1?.off_pctile)}</td>
                        <td>{rapmCell(r3?.off, r3?.off_pctile)}</td>
                      </tr>
                      <tr className="rapm-sub-row">
                        {!singlePlayer && <td className="rapm-col-rank" aria-hidden="true"></td>}
                        <td className="rapm-sub-label">Def</td>
                        <td>{rapmCell(r1?.def, r1?.def_pctile)}</td>
                        <td>{rapmCell(r3?.def, r3?.def_pctile)}</td>
                      </tr>
                      <tr className="rapm-sub-row rapm-sub-row-last">
                        {!singlePlayer && <td className="rapm-col-rank" aria-hidden="true"></td>}
                        <td className="rapm-sub-label">Tot</td>
                        <td>{rapmCell(r1?.total, r1?.total_pctile)}</td>
                        <td>{rapmCell(r3?.total, r3?.total_pctile)}</td>
                      </tr>
                    </>
                  )}
                </Fragment>
              )
            })}
          </tbody>
        </table>
      </div>

      <p className="rapm-credit">
        Possession data: Jeremias Engelmann (<a href="https://x.com/JerryEngelmann" target="_blank" rel="noopener noreferrer">@JerryEngelmann</a>),
        shared Nov 2026, snapshot as of ~Nov 15, 2026.
        Metrics computed independently; not official NBA stats.
      </p>
    </div>
  )
}

// A single RAPM value cell: `+2.19 (92p)` with the whole cell tinted by
// the stat's own percentile. Missing value → em-dash on a transparent cell.
// Missing percentile (sub-500-poss player) → value shown without the (Xp)
// suffix and with no background color.
function rapmCell(value, pctile) {
  if (value == null) {
    return <span className="rapm-missing">—</span>
  }
  const bg = colorForPctile(pctile)
  const sign = value > 0 ? '+' : ''
  const label = `${sign}${value.toFixed(2)}`
  return (
    <div className="rapm-cell" style={{ background: bg }}>
      <span className="rapm-value">{label}</span>
      {pctile != null && (
        <span className="rapm-pctile"> ({Math.round(pctile * 100)})</span>
      )}
    </div>
  )
}


// Per-season history list shown on single-player views (above the 1yr/3yr
// table). Just totals — simpler to scan at a glance — with the same
// pctile-tinted cell + yellow percentile convention as the main table.
// Seasons sorted newest first.
function CareerHistory({ history }) {
  const seasonsDesc = Object.keys(history).sort().reverse()
  return (
    <section className="rapm-history">
      <h3 className="rapm-history-title">Season-by-Season</h3>
      <div className="rapm-history-grid">
        <div className="rapm-history-table-col">
          <div className="rapm-table-wrap">
            <table className="rapm-table rapm-history-table">
              <thead>
                <tr>
                  <th className="rapm-col-name">Season</th>
                  <th className="rapm-col-val">Total RAPM</th>
                </tr>
              </thead>
              <tbody>
                {seasonsDesc.map((season) => {
                  const rec = history[season]
                  return (
                    <tr key={season}>
                      <td className="rapm-col-name">{season}</td>
                      <td>{rapmCell(rec?.total, rec?.total_pctile)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
        <div className="rapm-history-chart-col">
          <CareerRapmChart history={history} />
        </div>
      </div>
    </section>
  )
}

// Line chart of Total RAPM across every season in the player's history.
// X-axis read oldest → newest (left-to-right trajectory); dots tinted by
// each season's percentile using the same colorForPctile() curve as the
// cells; dashed reference line at 0 so +/- is instantly readable.
function CareerRapmChart({ history }) {
  // Data ordered oldest → newest for a readable trajectory
  const data = Object.keys(history).sort().map((season) => {
    const rec = history[season]
    return {
      season,
      total: rec?.total ?? null,
      pctile: rec?.total_pctile ?? null,
    }
  })

  // Padded y-domain centered on 0 so negative seasons stay visually
  // balanced vs positive ones; min 2pt range to avoid a flat-looking chart
  // for low-variance careers.
  const vals = data.map((d) => d.total).filter((v) => v != null)
  const absMax = vals.length ? Math.max(...vals.map(Math.abs)) : 2
  const bound = Math.max(2, Math.ceil(absMax + 0.5))

  return (
    <div className="rapm-chart-wrap">
      <ResponsiveContainer width="100%" height={260}>
        <LineChart data={data} margin={{ top: 10, right: 16, left: 0, bottom: 10 }}>
          {/* Dec 1 2026: swapped hardcoded rgba(255,255,255,…) strokes for CSS
              vars so the chart reads cleanly in both light + dark modes.
              Same pattern RollingPowerRating uses. */}
          <CartesianGrid stroke="var(--border)" strokeDasharray="2 3" vertical={false} />
          <XAxis
            dataKey="season"
            stroke="var(--text-dim)"
            fontSize={11}
            tickLine={false}
            axisLine={{ stroke: 'var(--border)' }}
            interval="preserveStartEnd"
            minTickGap={16}
          />
          <YAxis
            stroke="var(--text-dim)"
            fontSize={11}
            tickLine={false}
            axisLine={{ stroke: 'var(--border)' }}
            domain={[-bound, bound]}
            tickFormatter={(v) => (v > 0 ? `+${v}` : `${v}`)}
            width={36}
          />
          <ReferenceLine y={0} stroke="var(--text)" strokeOpacity={0.35} strokeDasharray="3 3" />
          <Tooltip
            contentStyle={{
              background: 'var(--code-bg)',
              border: '1px solid var(--border)',
              borderRadius: 4,
              fontSize: 12,
              color: 'var(--text-h)',
            }}
            labelStyle={{ color: 'var(--text-h)', fontWeight: 600 }}
            formatter={(value, _name, item) => {
              const pct = item?.payload?.pctile
              const pctStr = pct != null ? ` (${Math.round(pct * 100)}p)` : ''
              const sign = value > 0 ? '+' : ''
              return [`${sign}${value.toFixed(2)}${pctStr}`, 'Total RAPM']
            }}
          />
          <Line
            type="monotone"
            dataKey="total"
            stroke="#e03a3e"
            strokeWidth={2}
            connectNulls={false}
            dot={(props) => {
              const { cx, cy, payload } = props
              if (cx == null || cy == null) return null
              const fill = colorForPctile(payload.pctile)
              return (
                <circle
                  key={payload.season}
                  cx={cx}
                  cy={cy}
                  r={5}
                  fill={fill === 'transparent' ? '#555' : fill}
                  stroke="#fff"
                  strokeWidth={1}
                />
              )
            }}
            activeDot={{ r: 7, stroke: '#fff', strokeWidth: 2 }}
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}

// Mirror of colorForPctile() in PlayerStatsTable.jsx / CareerPage.jsx /
// ComparePage.jsx / PlayerProfilePage.jsx — kept inline to match the
// existing pattern in this codebase. If this ever becomes a shared
// util, lift all 5 copies together.
function colorForPctile(pctile) {
  if (pctile == null) return 'transparent'
  const BLUE = [63, 81, 181]    // 0th percentile
  const MID  = [138, 130, 144]  // 50th percentile
  const RED  = [200, 16, 46]    // 100th percentile (Hawks Torch Red)

  const [r1, g1, b1] = pctile <= 0.5 ? BLUE : MID
  const [r2, g2, b2] = pctile <= 0.5 ? MID  : RED
  const t = pctile <= 0.5 ? pctile * 2 : (pctile - 0.5) * 2

  const r = Math.round(r1 + (r2 - r1) * t)
  const g = Math.round(g1 + (g2 - g1) * t)
  const b = Math.round(b1 + (b2 - b1) * t)
  return `rgb(${r}, ${g}, ${b})`
}
