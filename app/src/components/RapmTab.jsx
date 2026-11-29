import { Fragment, useState } from 'react'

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
              <th className="rapm-col-name">Player</th>
              <th className="rapm-col-val">1-Year RAPM</th>
              <th className="rapm-col-val">3-Year RAPM</th>
              <th className="rapm-col-poss">Poss (1yr / 3yr)</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((player) => {
              const r1 = player.rapm?.['1yr']
              const r3 = player.rapm?.['3yr']
              const isOpen = expanded.has(player.id)
              return (
                <Fragment key={player.id}>
                  <tr
                    className={`rapm-row ${isOpen ? 'is-open' : ''}`}
                    onClick={() => toggle(player.id)}
                  >
                    <td className="rapm-col-name">
                      {player.name}
                    </td>
                    <td>{rapmCell(r1?.total, r1?.total_pctile)}</td>
                    <td>{rapmCell(r3?.total, r3?.total_pctile)}</td>
                    <td className="rapm-col-poss">
                      {possPair(r1?.poss, r3?.poss)}
                    </td>
                  </tr>
                  {isOpen && (
                    <>
                      <tr className="rapm-sub-row">
                        <td className="rapm-sub-label">Off</td>
                        <td>{rapmCell(r1?.off, r1?.off_pctile)}</td>
                        <td>{rapmCell(r3?.off, r3?.off_pctile)}</td>
                        <td></td>
                      </tr>
                      <tr className="rapm-sub-row">
                        <td className="rapm-sub-label">Def</td>
                        <td>{rapmCell(r1?.def, r1?.def_pctile)}</td>
                        <td>{rapmCell(r3?.def, r3?.def_pctile)}</td>
                        <td></td>
                      </tr>
                      <tr className="rapm-sub-row rapm-sub-row-last">
                        <td className="rapm-sub-label">Tot</td>
                        <td>{rapmCell(r1?.total, r1?.total_pctile)}</td>
                        <td>{rapmCell(r3?.total, r3?.total_pctile)}</td>
                        <td></td>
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

function possPair(p1, p3) {
  const fmt = (v) => (v == null ? '—' : v.toLocaleString())
  return <span className="rapm-poss">{fmt(p1)} / {fmt(p3)}</span>
}


// Per-season history list shown on single-player views (above the 1yr/3yr
// table). Just totals — simpler to scan at a glance — with the same
// pctile-tinted cell + yellow percentile convention as the main table.
// Seasons sorted newest first.
function CareerHistory({ history }) {
  const seasons = Object.keys(history).sort().reverse()
  return (
    <section className="rapm-history">
      <h3 className="rapm-history-title">Season-by-Season</h3>
      <div className="rapm-table-wrap">
        <table className="rapm-table rapm-history-table">
          <thead>
            <tr>
              <th className="rapm-col-name">Season</th>
              <th className="rapm-col-val">Total RAPM</th>
              <th className="rapm-col-poss">Possessions</th>
            </tr>
          </thead>
          <tbody>
            {seasons.map((season) => {
              const rec = history[season]
              return (
                <tr key={season}>
                  <td className="rapm-col-name">{season}</td>
                  <td>{rapmCell(rec?.total, rec?.total_pctile)}</td>
                  <td className="rapm-col-poss">
                    {rec?.poss != null ? rec.poss.toLocaleString() : '—'}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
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
