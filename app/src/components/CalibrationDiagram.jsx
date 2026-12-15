import { useEffect, useMemo, useState } from 'react'
import {
  ScatterChart, Scatter, XAxis, YAxis, CartesianGrid, Tooltip,
  ReferenceLine, ResponsiveContainer, ZAxis, Cell,
} from 'recharts'

/**
 * Reliability diagram — #21 of post-launch-followups.
 *
 * Reads scored_predictions-<season>.jsonl (produced daily by #22 Phase 4
 * score_predictions.mjs) and plots predicted win-probability vs. actual
 * observed win rate. A perfectly-calibrated model lands exactly on the
 * diagonal: "when we said 70%, home teams actually won 70% of those games."
 * Above the line = under-confident. Below = over-confident.
 *
 * Design decisions (settled Dec 15 PM — see post-launch-followups.md #21):
 *
 *   Q1 Snapshot selection: "official" prediction per game picked via a
 *       cascade (pre_tipoff > pm > am). Reflects what the dashboard
 *       actually showed users most recently before tip. Flagged as a v2
 *       enhancement: toggle to switch between pre_tipoff / pm / am
 *       slices once we have more pre_tipoff samples (~14 as of ship).
 *
 *   Q2 Bucket granularity: 10% bins (10 buckets). Classic default at the
 *       ~300-500 sample size. One-line swap to 5% bins later in the
 *       season once each bucket can carry 50+ games reliably.
 *
 *   Q3 Minimum games per bucket: 5. Below that, suppress the dot — a
 *       3-of-4-games bucket would read as hugely miscalibrated when
 *       it's really just tiny-sample noise.
 *
 *   Q4 Location: Insights tab (this file). Flagged as potentially
 *       movable to a Player Projections sub-tab if that fits better.
 *
 *   Q5 Metric: win probability only for v1. Spread/total calibration
 *       could become separate scatter plots in v2.
 */

const BUCKET_WIDTH = 0.10   // 10% bins
const MIN_SAMPLES = 5        // suppress dots for buckets smaller than this
const RUN_PRIORITY = { pre_tipoff: 3, pm: 2, am: 1 }  // higher wins the cascade

export default function CalibrationDiagram({ season }) {
  const [rows, setRows] = useState(null)
  const [loadErr, setLoadErr] = useState(null)

  useEffect(() => {
    let cancelled = false
    fetch(`/scored_predictions-${season}.jsonl`)
      .then((r) => (r.ok ? r.text() : null))
      .then((text) => {
        if (cancelled) return
        if (!text) { setLoadErr('file not found'); return }
        // Parse JSONL (one object per line, some lines may be blank).
        const parsed = []
        for (const line of text.split('\n')) {
          const trimmed = line.trim()
          if (!trimmed) continue
          try { parsed.push(JSON.parse(trimmed)) } catch { /* skip malformed */ }
        }
        setRows(parsed)
      })
      .catch((e) => { if (!cancelled) setLoadErr(e.message || 'fetch failed') })
    return () => { cancelled = true }
  }, [season])

  // Aggregate: pick the "official" prediction per game (pre_tipoff > pm > am),
  // bucket by 10% predicted win-prob, compute actual win rate per bucket.
  const { buckets, totalGames, officialCounts } = useMemo(() => {
    if (!rows) return { buckets: [], totalGames: 0, officialCounts: {} }

    // Step 1: group scored rows by game_id, pick the one with highest-priority run.
    const byGame = new Map()
    for (const r of rows) {
      // Skip replayed snapshots (inputs_as_of present means re-derived from
      // historical state, not an actual live prediction we showed users).
      if (r.replayed) continue
      // Skip rows missing a run tag entirely (shouldn't happen for live snapshots).
      const runPriority = RUN_PRIORITY[r.run] || 0
      if (runPriority === 0) continue
      const prior = byGame.get(r.game_id)
      if (!prior || runPriority > (RUN_PRIORITY[prior.run] || 0)) {
        byGame.set(r.game_id, r)
      }
    }

    const official = Array.from(byGame.values())

    // Step 2: count by `run` tag so we can show the mix (helps debug "where's
    // the pre_tipoff coverage?" when the viz looks weird).
    const counts = { pre_tipoff: 0, pm: 0, am: 0 }
    for (const r of official) counts[r.run] = (counts[r.run] || 0) + 1

    // Step 3: bucket by predicted win_prob_home. Include EVERY bin (even empty)
    // for a consistent x-axis; filter dots by MIN_SAMPLES at render time.
    const bins = []
    for (let i = 0; i < 1 / BUCKET_WIDTH; i++) {
      const lo = i * BUCKET_WIDTH
      const hi = lo + BUCKET_WIDTH
      bins.push({ lo, hi, mid: (lo + hi) / 2, games: [], wins: 0 })
    }
    for (const r of official) {
      const p = r.predicted?.win_prob_home
      const won = r.actual?.home_won
      if (p == null || won == null) continue
      // Edge case: p === 1.0 would land past the last bin. Clamp to the last bin.
      const idx = Math.min(Math.floor(p / BUCKET_WIDTH), bins.length - 1)
      bins[idx].games.push({ p, won })
      if (won) bins[idx].wins++
    }

    // Step 4: compute actual win rate per bin.
    for (const b of bins) {
      b.n = b.games.length
      b.actual_rate = b.n > 0 ? b.wins / b.n : null
      // Average predicted prob in the bin (more honest than using the midpoint
      // when the distribution inside a bin is skewed — e.g. a bin of 50-60%
      // with all values at 51% should plot at x=0.51, not x=0.55).
      b.avg_pred = b.n > 0 ? b.games.reduce((s, g) => s + g.p, 0) / b.n : null
    }

    return { buckets: bins, totalGames: official.length, officialCounts: counts }
  }, [rows])

  if (loadErr) {
    return (
      <div className="calibration-widget">
        <h3>Calibration</h3>
        <p className="calibration-empty">Couldn't load scored predictions ({loadErr}).</p>
      </div>
    )
  }
  if (rows === null) {
    return (
      <div className="calibration-widget">
        <h3>Calibration</h3>
        <p className="calibration-empty">Loading…</p>
      </div>
    )
  }
  if (totalGames === 0) {
    return (
      <div className="calibration-widget">
        <h3>Calibration</h3>
        <p className="calibration-empty">
          No official (am / pm / pre_tipoff) predictions scored yet this season.
        </p>
      </div>
    )
  }

  // Build the chart data — only bins with enough samples.
  const chartData = buckets
    .filter((b) => b.n >= MIN_SAMPLES)
    .map((b) => ({
      x: b.avg_pred,          // average predicted win prob in this bin
      y: b.actual_rate,       // observed win rate
      n: b.n,                 // sample size (scales the dot)
      range: `${Math.round(b.lo * 100)}–${Math.round(b.hi * 100)}%`,
    }))

  const suppressedBins = buckets.filter((b) => b.n > 0 && b.n < MIN_SAMPLES).length

  return (
    <div className="calibration-widget">
      <div className="calibration-header">
        <h3>Forecast calibration</h3>
        <p className="calibration-subtitle">
          Reliability diagram — how often each predicted win-probability bucket actually came true.
          <br/>
          <span className="calibration-meta">
            {totalGames} games scored · pre-tipoff {officialCounts.pre_tipoff ?? 0} · pm {officialCounts.pm ?? 0} · am {officialCounts.am ?? 0}
          </span>
        </p>
      </div>
      <div className="calibration-chart-wrap">
        <ResponsiveContainer width="100%" height={340}>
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
            {/* Perfect-calibration diagonal reference line */}
            <ReferenceLine
              segment={[{ x: 0, y: 0 }, { x: 1, y: 1 }]}
              stroke="var(--text-dim)"
              strokeDasharray="4 4"
              ifOverflow="extendDomain"
            />
            <Scatter data={chartData} fill="var(--accent)" />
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
