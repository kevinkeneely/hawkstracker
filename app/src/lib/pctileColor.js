/**
 * Shared percentile → color helper, extracted from PlayerStatsTable.jsx so
 * other pages (HimPage, etc.) can render percentile-shaded cells with the
 * same visual language.
 *
 * Scale: blue at 0th percentile → gray at 50th → Hawks Torch Red at 100th.
 * Returns an rgb() string, or 'transparent' for a missing percentile.
 */
export function colorForPctile(pctile) {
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


/**
 * Assign percentiles (stored on 0..1 scale so PctileCell's existing
 * display math keeps working) across a player pool.
 *
 * - Only the sole leader (players whose value == the top value) receives
 *   exactly 1.0 — which PctileCell displays as 100.
 * - Everyone else is floored with Math.floor((i / n) * 100) and capped at
 *   99, so a rank-2 player with raw pctile 0.997 cannot round up to 100.
 *
 * @param {Array} players       — full pool (no UI filtering); wider pool
 *                                  = more granular percentiles at the top.
 * @param {Function} getter     — (player) => numeric value
 * @param {Object} opts
 * @param {boolean} opts.higherIsBetter — default true; set false for
 *                                         lower-is-better stats (TOV).
 * @returns {Map<player_id, pctile_in_0_1>}
 *
 * Replaces the old `i / (n - 1)` formula which gave rank-2 a raw pctile
 * of 0.997, which Math.round(99.7) then snapped up to 100 — causing the
 * multiple-100 bug in HIM/O-HIM/hWins columns (Session 13 PM discovery).
 */
export function buildPercentileMap(players, getter, { higherIsBetter = true } = {}) {
  const valid = players
    .map((p) => ({ id: p.player_id, val: Number(getter(p)) }))
    .filter((d) => Number.isFinite(d.val))
  const n = valid.length
  if (n === 0) return new Map()
  // Sort ascending (worst -> best) so index = count strictly worse
  valid.sort((a, b) => (higherIsBetter ? a.val - b.val : b.val - a.val))
  const bestVal = valid[n - 1].val
  const map = new Map()
  let i = 0
  while (i < n) {
    let j = i
    while (j + 1 < n && valid[j + 1].val === valid[i].val) { j += 1 }
    const isTop = valid[i].val === bestVal
    const pct = isTop ? 100 : Math.min(99, Math.floor((i / n) * 100))
    for (let k = i; k <= j; k += 1) { map.set(valid[k].id, pct / 100) }
    i = j + 1
  }
  return map
}
