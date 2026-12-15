import { useEffect, useMemo, useState } from 'react'
import {
  ScatterChart, Scatter, XAxis, YAxis, CartesianGrid, Tooltip,
  ReferenceLine, ResponsiveContainer, ZAxis,
} from 'recharts'

/**
 * Reliability diagram — #21 of post-launch-followups.
 *
 * Reads the pre-aggregated calibration-<season>.json (produced daily by
 * pipeline/aggregate_calibration.mjs). That summary is ~1KB vs. the
 * 3.8MB raw scored_predictions JSONL, which matters because this widget
 * now renders on every upcoming-game BoxScorePage view.
 *
 * Design decisions (settled Dec 15 PM — see post-launch-followups #21):
 *
 *   Q1 Snapshot selection: "official" prediction per game picked via a
 *       cascade (pre_tipoff > pm > am). The cascade happens in the
 *       pipeline aggregator, not here — frontend consumes buckets as-is.
 *   Q2 Bucket granularity: 10% bins (10 buckets). Pipeline constant.
 *   Q3 Minimum games per bucket: 5. Rendered as suppressed-with-footnote.
 *   Q4 Location: BoxScorePage (upcoming games only, Option B of the
 *       placement choice). Was briefly on Insights tab Dec 15 PM before
 *       Kevin moved it here — the prediction + calibration pairing reads
 *       better than an Insights-tab standalone.
 *   Q5 Metric: win probability only for v1.
 */

const MIN_SAMPLES = 5  // hide buckets smaller than this

// Site-accent hex. Recharts SVG fills don't resolve CSS vars at paint
// time — a `fill="var(--accent)"` falls through to Recharts' default blue.
// Hardcoded here; matches the `--accent` value in index.css. If the site
// accent ever changes, update this + the index.css var together.
const ACCENT = '#C8102E'

export default function CalibrationDiagram({ season, compact = false }) {
  const [summary, setSummary] = useState(null)
  const [loadErr, setLoadErr] = useState(null)

  useEffect(() => {
    let cancelled = false
    fetch(`/calibration-${season}.json`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (cancelled) return
        if (!d) { setLoadErr('summary not available yet'); return }
        setSummary(d)
      })
      .catch((e) => { if (!cancelled) setLoadErr(e.message || 'fetch failed') })
    return () => { cancelled = true }
  }, [season])

  // Shape for recharts — only buckets meeting the sample floor get dots.
  const { chartData, suppressedBins, meta } = useMemo(() => {
    if (!summary?.buckets) return { chartData: [], suppressedBins: 0, meta: null }
    const data = []
    let suppressed = 0
    for (const b of summary.buckets) {
      if (b.n >= MIN_SAMPLES) {
        data.push({
          x: b.avg_pred,
          y: b.actual_rate,
          n: b.n,
          range: `${Math.round(b.lo * 100)}–${Math.round(b.hi * 100)}%`,
        })
      } else if (b.n > 0) {
        suppressed++
      }
    }
    return {
      chartData: data,
      suppressedBins: suppressed,
      meta: {
        total: summary.total_games,
        by_run: summary.by_run,
        generated_at: summary.generated_at,
      },
    }
  }, [summary])

  if (loadErr) {
    return (
      <div className="calibration-widget">
        <p className="calibration-empty">Couldn't load calibration summary ({loadErr}).</p>
      </div>
    )
  }
  if (summary === null) {
    return (
      <div className="calibration-widget">
        <p className="calibration-empty">Loading…</p>
      </div>
    )
  }
  if (meta?.total === 0) {
    return (
      <div className="calibration-widget">
        <p className="calibration-empty">
          No scored predictions yet this season — the calibration chart needs a few
          games to settle before it says anything useful.
        </p>
      </div>
    )
  }

  const chartHeight = compact ? 260 : 340

  return (
    <div className="calibration-widget">
      {!compact && (
        <div className="calibration-header">
          <h3>Forecast calibration</h3>
          <p className="calibration-subtitle">
            Reliability diagram — how often each predicted win-probability bucket actually came true.
            <br/>
            <span className="calibration-meta">
              {meta.total} games scored · pre-tipoff {meta.by_run.pre_tipoff ?? 0} · pm {meta.by_run.pm ?? 0} · am {meta.by_run.am ?? 0}
            </span>
          </p>
        </div>
      )}
      <div className="calibration-chart-wrap">
        <ResponsiveContainer width="100%" height={chartHeight}>
          <ScatterChart margin={{ top: 10, right: 20, left: 10, bottom: 30 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
            <XAxis
              type="number"
              dataKey="x"
              domain={[0, 1]}
              ticks={[0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]}
              tickFormatter={(v) => `${Math.round(v * 100)}%`}
              stroke="var(--text-dim)"
              label={{ value: 'Predicted home win %', position: 'insideBottom', offset: -15, fill: 'var(--text-dim)' }}
            />
            <YAxis
              type="number"
              dataKey="y"
              domain={[0, 1]}
              ticks={[0, 0.2, 0.4, 0.6, 0.8, 1.0]}
              tickFormatter={(v) => `${Math.round(v * 100)}%`}
              stroke="var(--text-dim)"
              label={{ value: 'Actual home win %', angle: -90, position: 'insideLeft', fill: 'var(--text-dim)' }}
            />
            <ZAxis type="number" dataKey="n" range={[40, 400]} />
            <Tooltip
              cursor={{ strokeDasharray: '3 3' }}
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null
                const d = payload[0].payload
                return (
                  <div className="calibration-tooltip">
                    <div className="calibration-tt-row"><strong>{d.range}</strong></div>
                    <div className="calibration-tt-row">predicted: {(d.x * 100).toFixed(1)}%</div>
                    <div className="calibration-tt-row">actual: {(d.y * 100).toFixed(1)}%</div>
                    <div className="calibration-tt-row calibration-tt-n">n = {d.n} games</div>
                  </div>
                )
              }}
            />
            <ReferenceLine
              segment={[{ x: 0, y: 0 }, { x: 1, y: 1 }]}
              stroke="var(--text-dim)"
              strokeDasharray="4 4"
              ifOverflow="extendDomain"
            />
            <Scatter data={chartData} fill={ACCENT} />
          </ScatterChart>
        </ResponsiveContainer>
      </div>
      <p className="calibration-footnote">
        Each dot is a 10% bucket. Dot size scales with sample count. The dashed
        diagonal is perfect calibration — above means under-confident, below
        means over-confident.
        {suppressedBins > 0 && (
          <> {suppressedBins} bucket{suppressedBins === 1 ? '' : 's'} hidden (fewer than {MIN_SAMPLES} games).</>
        )}
      </p>
    </div>
  )
}

/**
 * Compact game-specific callout — "We said 65%. Historically when we've
 * predicted 60-70%, home teams actually won X%."
 *
 * Standalone component so BoxScorePage can render it directly under the
 * prediction, with the full diagram collapsed below it.
 */
export function CalibrationCallout({ season, predictedWinProbHome }) {
  const [summary, setSummary] = useState(null)

  useEffect(() => {
    let cancelled = false
    fetch(`/calibration-${season}.json`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (!cancelled && d) setSummary(d) })
      .catch(() => {})
    return () => { cancelled = true }
  }, [season])

  if (!summary || predictedWinProbHome == null) return null

  // Find the bucket this prediction lands in.
  const p = predictedWinProbHome
  const bucket = summary.buckets.find((b) => p >= b.lo && p < b.hi)
    || summary.buckets[summary.buckets.length - 1]  // p === 1.0 clamps to last bucket
  if (!bucket || bucket.n < MIN_SAMPLES) {
    // Not enough history at this confidence level to say anything useful.
    return null
  }

  const predPct = Math.round(p * 100)
  const actualPct = Math.round(bucket.actual_rate * 100)
  const rangePct = `${Math.round(bucket.lo * 100)}–${Math.round(bucket.hi * 100)}%`
  const delta = actualPct - predPct
  const direction =
    Math.abs(delta) < 5 ? 'close to calibrated'
      : delta > 0 ? 'under-confident at this level'
      : 'over-confident at this level'

  return (
    <div className="calibration-callout">
      <p>
        <strong>Model says {predPct}%.</strong> Historically when we've predicted
        in the <strong>{rangePct}</strong> range this season, home teams actually
        won <strong>{actualPct}%</strong> of the time ({bucket.n} games) — {direction}.
      </p>
    </div>
  )
}
