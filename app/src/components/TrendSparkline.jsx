import { LineChart, Line, YAxis, Tooltip, ReferenceLine, ResponsiveContainer } from 'recharts'

/**
 * Tiny inline line chart for a single stat's game-by-game progression.
 * Last-N window highlighted vs full-season faded, season-average reference
 * line drawn across. Tooltip shows the game context (date vs opp + value).
 *
 * Expects `games` as an array of { date, opp_tricode, value } in chronological
 * order. `value` can be null for games the player missed; recharts skips nulls.
 *
 * Variants:
 *   `pct`  — multiply raw value by 100 for display, append '%'
 *   `rating` — pretty-print with +/- sign for net rating
 *   default — one decimal place
 */
export default function TrendSparkline({
  games,
  windowSize = 10,
  format = 'num',
  color = '#e03a3e',
  height = 48,
}) {
  const totalGames = games.length
  const windowStart = Math.max(0, totalGames - windowSize)

  // Add an index for recharts and a boolean "in rolling window"
  const data = games.map((g, i) => ({
    ...g,
    idx: i,
    inWindow: i >= windowStart,
  }))

  // Season average across non-null values (reference line)
  const validValues = data.filter((d) => d.value != null).map((d) => d.value)
  const seasonAvg = validValues.length
    ? validValues.reduce((a, b) => a + b, 0) / validValues.length
    : null

  // Last-N (rolling window) average across non-null values. Drawn as a
  // second, amber reference line so you can read recent form against both
  // the full-season baseline and the rolling baseline at a glance.
  const windowValues = data
    .slice(windowStart)
    .filter((d) => d.value != null)
    .map((d) => d.value)
  const windowAvg = windowValues.length
    ? windowValues.reduce((a, b) => a + b, 0) / windowValues.length
    : null

  return (
    <div style={{ width: '100%', height }}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 4, right: 4, bottom: 4, left: 4 }}>
          <YAxis hide domain={['dataMin', 'dataMax']} />
          {seasonAvg != null && (
            <ReferenceLine
              y={seasonAvg}
              stroke="var(--text)"
              strokeOpacity={0.65}
              strokeDasharray="2 3"
              strokeWidth={1}
            />
          )}
          {windowAvg != null && (
            <ReferenceLine
              y={windowAvg}
              stroke="var(--trend-window)"
              strokeOpacity={0.55}
              strokeDasharray="2 3"
              strokeWidth={1}
            />
          )}
          <Line
            type="monotone"
            dataKey="value"
            stroke={color}
            strokeWidth={1.75}
            /* Nov 19: one dot per game, same visual pattern as the
               cumulative point-differential chart (small filled circle,
               background-colored 1px stroke for a crisp outline against
               the line and the dashed reference lines). r:2 instead of
               r:3 since the sparkline is ~48px tall, not 420px like the
               point-diff chart — scaled down proportionally. recharts
               skips dots at null values automatically. */
            /* Nov 29: in-window dots render bolder (bigger radius + thicker
               outline) than out-of-window dots so the user can see at a
               glance which games are feeding the "Last N" rolling average.
               Out-of-window dots are kept but faded. Nulls still skip. */
            dot={(props) => {
              const { cx, cy, payload } = props
              if (cx == null || cy == null) return null
              const inWin = payload.inWindow
              return (
                <circle
                  cx={cx}
                  cy={cy}
                  r={inWin ? 3 : 2}
                  fill={color}
                  fillOpacity={inWin ? 1 : 0.55}
                  stroke="var(--bg)"
                  strokeWidth={inWin ? 1.5 : 1}
                />
              )
            }}
            activeDot={{ r: 4, fill: color, stroke: 'var(--bg)', strokeWidth: 1.5 }}
            isAnimationActive={false}
            connectNulls
          />
          <Tooltip
            content={({ active, payload }) => {
              if (!active || !payload?.length) return null
              const d = payload[0].payload
              return (
                <div className="spark-tooltip">
                  <div className="spark-tt-date">
                    {d.date} · {d.home_away === 'home' ? 'vs' : '@'} {d.opp_tricode}
                  </div>
                  <div className="spark-tt-value">{formatValue(d.value, format)}</div>
                </div>
              )
            }}
            cursor={{ stroke: 'var(--border)', strokeWidth: 1 }}
            /* Position the tooltip above the sparkline so it doesn't cover
               the point being hovered. allowEscapeViewBox on the Y axis
               lets it float up above the chart's own clip area. On the X
               axis we keep it CONSTRAINED — when it was allowed to escape
               X, tapping a sparkline point near the right edge of the
               screen on mobile made the tooltip extend past the viewport,
               pushing the whole page to scroll horizontally. Users on
               phones read that as the page being "cropped" / broken. */
            position={{ y: -70 }}
            allowEscapeViewBox={{ x: false, y: true }}
            wrapperStyle={{ pointerEvents: 'none', zIndex: 100 }}
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}

export function formatValue(v, format) {
  if (v == null) return '—'
  if (format === 'pct') return `${(v * 100).toFixed(1)}%`
  if (format === 'rating') return `${v > 0 ? '+' : ''}${v.toFixed(1)}`
  return v.toFixed(1)
}
