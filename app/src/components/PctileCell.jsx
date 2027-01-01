import { colorForPctile } from '../lib/pctileColor'

/**
 * Shared percentile-shaded cell component, extracted from PlayerStatsTable.jsx
 * so HimPage and other league-wide pages can reuse the same visual language.
 *
 * Props:
 *  - value: already-formatted string to display (e.g. "+7.25", "4.1", "24")
 *  - pctile: percentile ∈ [0, 1] or null; drives the background color
 *  - faded: string class (usually 'faded' or '') — adds hatched/muted treatment
 *           for low-sample rows, matching the look PlayerStatsTable uses for
 *           unqualified rows
 *  - invert: if true, flips the gradient (used for TOV-style stats where
 *            lower is better)
 *  - showPctile: when true, renders a small badge underneath the value with
 *                the rounded percentile rank (e.g. "93")
 *  - badge: optional {symbol, title} object — small badge beside the value
 *           (used in PlayerStatsTable for full-season markers)
 */
export default function PctileCell({ value, pctile, faded = '', invert = false, showPctile = false, badge = null }) {
  const colorPctile = invert && pctile != null ? 1 - pctile : pctile
  const bg = colorForPctile(colorPctile)
  const className = ['pctile-cell', faded].filter(Boolean).join(' ')
  const showBadge = showPctile && pctile != null
  return (
    <td className={className} style={{ backgroundColor: bg }}>
      <div className="pctile-cell-value">
        {value}
        {badge && (
          <span className="tracking-full-season-badge" title={badge.title} aria-label={badge.title}>
            {badge.symbol}
          </span>
        )}
      </div>
      {showBadge && (
        <div className="pctile-cell-badge">{Math.floor(colorPctile * 100 + 1e-9)}</div>
      )}
    </td>
  )
}
