/**
 * ResultsPage — per-game prediction results view.
 *
 * Opened Dec 8, 2026 as the v1 build of the D&T-style results view
 * (post-launch-followups-part2.md). Reads scored_predictions-<SEASON>.jsonl
 * (produced by pipeline/score_predictions.mjs — #22 Phase 4) and shows,
 * for one calendar day at a time, every game played with predicted vs
 * actual margin, win prob, scores, and (on click-to-expand) per-player
 * predicted-vs-actual.
 *
 * Differentiation from Dunks & Threes' comparable view (which was the
 * reference):
 *   - Prediction evolution: we snapshot AM, PM, and pre-tipoff, so each
 *     game row shows the three prediction dots across the day — makes it
 *     visible that we updated when evidence changed, not just the final
 *     prediction. D&T shows one prediction.
 *   - Bullet chart with 80% interval instead of density curve — reads as
 *     "we expected this range, actual landed here" rather than a smooth
 *     probability shape. Reuses the uncertainty-band conventions from #25.
 *   - Per-player expansion — click a game row to see which players we
 *     projected well vs missed on. D&T is team-level only.
 */
import { useEffect, useMemo, useState } from 'react'
import TeamLogo from '../components/TeamLogo'

// Standard NBA margin standard deviation (pts) — well-known empirical value
// around 12–13 across the last decade. Backfill of our 169 scored snapshots
// gave mean |margin_miss|=11.3 which maps to σ≈14.2 assuming unbiased, so 13
// is a reasonable center. Used to render the 80% prediction interval bar.
// Could be made data-driven later by computing from the loaded data.
const MARGIN_SIGMA = 13
const Z_80 = 1.282 // z-score for 80% two-sided CI
const BAND_HALF = MARGIN_SIGMA * Z_80 // ≈16.6 pts half-width

// Bullet chart horizontal domain, in pts. We draw -40..+40.
const AXIS_MIN = -40
const AXIS_MAX = 40
function toPct(x) {
  // Linear map AXIS_MIN..AXIS_MAX → 0..100 (%)
  const clamped = Math.max(AXIS_MIN, Math.min(AXIS_MAX, x))
  return ((clamped - AXIS_MIN) / (AXIS_MAX - AXIS_MIN)) * 100
}

function fmtDate(iso) {
  // "2026-12-07" → "Monday, December 7, 2026"
  // Parse explicitly to avoid TZ shifts from `new Date("2026-12-07")`
  // interpreting as UTC midnight (which lands on Dec 6 in ET).
  const [y, m, d] = iso.split('-').map(Number)
  const dt = new Date(y, m - 1, d)
  return dt.toLocaleDateString('en-US', {
    weekday: 'long', month: 'long', day: 'numeric', year: 'numeric',
  })
}

function addDays(iso, n) {
  const [y, m, d] = iso.split('-').map(Number)
  const dt = new Date(y, m - 1, d + n)
  const pad = (x) => String(x).padStart(2, '0')
  return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}`
}

/* ─── Data loading + grouping ─────────────────────────────────────── */

// Loads scored_predictions-<season>.jsonl and returns rows grouped by game
// and indexed by date. Each `game` carries all snapshots for that game_id
// sorted chronologically; the LATEST snapshot is the "official" prediction
// for visual rendering, earlier ones are shown as evolution dots.
function groupScored(rows) {
  const byGame = new Map()
  for (const r of rows) {
    if (!byGame.has(r.game_id)) byGame.set(r.game_id, [])
    byGame.get(r.game_id).push(r)
  }
  const games = []
  for (const [gid, snaps] of byGame.entries()) {
    snaps.sort((a, b) => a.snapshot_ts.localeCompare(b.snapshot_ts))
    games.push({ game_id: gid, snapshots: snaps, latest: snaps[snaps.length - 1] })
  }
  // Group by date (from latest snapshot — all snapshots for a game share the same date anyway)
  const byDate = new Map()
  for (const g of games) {
    const d = g.latest.date
    if (!byDate.has(d)) byDate.set(d, [])
    byDate.get(d).push(g)
  }
  // Sort games within each date by start time proxy: snapshot_ts ASC
  for (const list of byDate.values()) {
    list.sort((a, b) => a.latest.snapshot_ts.localeCompare(b.latest.snapshot_ts))
  }
  const dates = [...byDate.keys()].sort()
  return { byDate, dates }
}

/* ─── Bullet chart ────────────────────────────────────────────────── */

function BulletChart({ game }) {
  const latest = game.latest
  const predMargin = -latest.predicted.spread // snapshot spread is home-POV (neg = home favored)
  const actualMargin = latest.actual.margin
  const bandLo = predMargin - BAND_HALF
  const bandHi = predMargin + BAND_HALF

  const zero = toPct(0)
  const meanPct = toPct(predMargin)
  const actPct = toPct(actualMargin)
  const bandLoPct = toPct(bandLo)
  const bandHiPct = toPct(bandHi)

  // Evolution dots: all snapshots' predicted margins. Color-code by run.
  const runColor = { am: '#7aa2b8', pm: '#d49a4a', pre_tipoff: '#e03a3e' }
  const evoDots = game.snapshots.map((s) => ({
    pct: toPct(-s.predicted.spread),
    color: runColor[s.run] || '#999',
    run: s.run,
    ts: s.snapshot_ts,
  }))

  return (
    <div className="results-bullet" role="img" aria-label={`Predicted margin ${predMargin.toFixed(1)}, actual ${actualMargin}`}>
      <div className="results-bullet-axis">
        <span className="results-bullet-axis-label">{latest.away_tricode}</span>
        <span className="results-bullet-axis-label results-bullet-axis-right">{latest.home_tricode}</span>
      </div>
      <svg className="results-bullet-svg" viewBox="0 0 100 24" preserveAspectRatio="none">
        {/* Horizontal axis track — spans the chart's full width so an outlier
            actual diamond lands ON a visible axis instead of looking like it's
            floating free from the band when we missed badly. */}
        <line x1={0} y1={12} x2={100} y2={12} stroke="var(--border)" strokeWidth="0.4" opacity="0.6" />
        {/* End caps on the axis */}
        <line x1={0.3} y1={9} x2={0.3} y2={15} stroke="var(--border)" strokeWidth="0.4" opacity="0.6" />
        <line x1={99.7} y1={9} x2={99.7} y2={15} stroke="var(--border)" strokeWidth="0.4" opacity="0.6" />
        {/* Pickem line at 0 */}
        <line x1={zero} y1={3} x2={zero} y2={21} stroke="var(--text-m)" strokeWidth="0.3" strokeDasharray="1 1" opacity="0.5" />
        {/* 80% prediction interval band */}
        <rect x={bandLoPct} y={9} width={Math.max(0, bandHiPct - bandLoPct)} height={6}
              fill="var(--accent, #e03a3e)" opacity="0.22" rx="1" />
        {/* Predicted mean tick */}
        <line x1={meanPct} y1={6} x2={meanPct} y2={18} stroke="var(--accent, #e03a3e)" strokeWidth="0.8" />
        {/* Actual outcome marker (diamond) */}
        <polygon points={`${actPct},6 ${actPct + 1.2},12 ${actPct},18 ${actPct - 1.2},12`}
                 fill="var(--text-h)" stroke="var(--bg)" strokeWidth="0.3" />
        {/* Evolution dots (small, muted) for each snapshot */}
        {evoDots.map((d, i) => (
          <circle key={`${d.ts}-${i}`} cx={d.pct} cy={21} r={0.9} fill={d.color}>
            <title>{d.run}: {latest.away_tricode} {d.pct < zero ? '+' : ''}{(-latest.predicted.spread).toFixed(1)}</title>
          </circle>
        ))}
      </svg>
    </div>
  )
}

/* ─── Per-player expansion ────────────────────────────────────────── */

function PerPlayerTable({ game }) {
  const snap = game.latest
  const [sortCol, setSortCol] = useState('pts_delta_abs')
  const rows = useMemo(() => {
    const list = snap.players
      .filter((p) => p.actual && (p.actual.min > 0 || p.pred.min > 0))
      .map((p) => ({
        ...p,
        pts_delta_abs: p.deltas ? Math.abs(p.deltas.pts) : -1,
      }))
    return list.sort((a, b) => b[sortCol] - a[sortCol])
  }, [snap, sortCol])

  function fmtDelta(v) {
    if (v == null) return '—'
    const s = v > 0 ? `+${v.toFixed(1)}` : v.toFixed(1)
    return s
  }

  // Group by team so the two squads are visually separated
  const byTeam = new Map()
  for (const p of rows) {
    if (!byTeam.has(p.team_id)) byTeam.set(p.team_id, [])
    byTeam.get(p.team_id).push(p)
  }
  const tricodeById = { [snap.home_team_id]: snap.home_tricode, [snap.away_team_id]: snap.away_tricode }

  return (
    <div className="results-players">
      {[snap.away_team_id, snap.home_team_id].map((tid) => (
        <div key={tid} className="results-players-team">
          <h4 className="results-players-team-head">{tricodeById[tid]}</h4>
          <table className="results-players-table">
            <thead>
              <tr>
                <th className="col-player">Player</th>
                <th>MIN</th>
                <th>Pred PTS</th>
                <th>Actual</th>
                <th>Δ</th>
                <th>Reb Δ</th>
                <th>Ast Δ</th>
              </tr>
            </thead>
            <tbody>
              {(byTeam.get(tid) || []).map((p) => (
                <tr key={p.player_id}>
                  <td className="col-player">{p.name}</td>
                  <td>{p.actual
                    ? `${p.pred.min != null ? Math.round(p.pred.min) : '—'}/${Math.round(p.actual.min)}`
                    : (p.pred.min != null ? Math.round(p.pred.min) : '—')}</td>
                  <td>{p.pred.pts != null ? p.pred.pts.toFixed(1) : '—'}</td>
                  <td>{p.actual ? p.actual.pts : '—'}</td>
                  <td className={`results-players-delta ${p.deltas && Math.abs(p.deltas.pts) >= 10 ? 'big' : ''}`}>
                    {p.deltas ? fmtDelta(p.deltas.pts) : '—'}
                  </td>
                  <td className="results-players-delta">{p.deltas ? fmtDelta(p.deltas.reb) : '—'}</td>
                  <td className="results-players-delta">{p.deltas ? fmtDelta(p.deltas.ast) : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </div>
  )
}

/* ─── Game row (collapsed + expandable) ──────────────────────────── */

function GameRow({ game, expanded, onToggle }) {
  const s = game.latest
  const predMargin = -s.predicted.spread
  const favCorrect = s.deltas.favorite_correct
  const hasEvo = game.snapshots.length > 1
  return (
    <div className={`results-game ${expanded ? 'is-expanded' : ''}`}>
      <button type="button" className="results-game-head" onClick={onToggle}
              aria-expanded={expanded} aria-label={`Toggle details for ${s.away_tricode} at ${s.home_tricode}`}>
        <div className="results-game-matchup">
          <span className="results-game-away">
            <TeamLogo teamId={s.away_team_id} size={18} />
            {s.away_tricode} {s.actual.away_pts}
          </span>
          <span className="results-game-sep">@</span>
          <span className="results-game-home">
            <TeamLogo teamId={s.home_team_id} size={18} />
            {s.home_tricode} {s.actual.home_pts}
          </span>
          {s.replayed && <span className="results-game-replayed-tag" title="Replayed snapshot — inputs reconstructed, not live">replayed</span>}
        </div>
        <div className="results-game-pred">
          <span className="results-game-pred-score">pred {s.predicted.proj_away_pts}-{s.predicted.proj_home_pts}</span>
          <span className="results-game-pred-wp">
            {(() => {
              const wp = s.predicted.win_prob_home
              const fav = wp >= 0.5 ? s.home_tricode : s.away_tricode
              const pct = Math.round((wp >= 0.5 ? wp : 1 - wp) * 100)
              return `${fav} ${pct}%`
            })()}
          </span>
        </div>
        <BulletChart game={game} />
        <div className="results-game-miss">
          <span className={`results-game-miss-val ${favCorrect ? 'ok' : 'bad'}`}>
            {favCorrect ? '✓' : '✗'} {s.deltas.margin_miss.toFixed(1)}
          </span>
        </div>
        <span className="results-game-expand-ind" aria-hidden="true">{expanded ? '▴' : '▾'}</span>
      </button>
      {expanded && <PerPlayerTable game={game} />}
    </div>
  )
}

/* ─── Day picker ──────────────────────────────────────────────────── */

function DayPicker({ date, dates, onChange }) {
  const idx = dates.indexOf(date)
  const hasPrev = idx > 0
  const hasNext = idx >= 0 && idx < dates.length - 1
  return (
    <div className="results-daypicker">
      <button type="button" className="results-daypicker-arrow" disabled={!hasPrev}
              onClick={() => hasPrev && onChange(dates[idx - 1])} aria-label="Previous day">‹</button>
      <label className="results-daypicker-label">
        <span className="results-daypicker-cal" aria-hidden="true">🗓</span>
        <span className="results-daypicker-text">{fmtDate(date)}</span>
        <input
          type="date"
          className="results-daypicker-input"
          value={date}
          min={dates[0]}
          max={dates[dates.length - 1]}
          onChange={(e) => e.target.value && onChange(e.target.value)}
          aria-label="Jump to date"
        />
      </label>
      <button type="button" className="results-daypicker-arrow" disabled={!hasNext}
              onClick={() => hasNext && onChange(dates[idx + 1])} aria-label="Next day">›</button>
    </div>
  )
}

/* ─── Main page ──────────────────────────────────────────────────── */

export default function ResultsPage({ season }) {
  const [rows, setRows] = useState(null)
  const [date, setDate] = useState(null)
  const [expanded, setExpanded] = useState(() => new Set())
  const [error, setError] = useState(null)

  useEffect(() => {
    setRows(null); setDate(null); setError(null)
    fetch(`/scored_predictions-${season}.jsonl`)
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.text() })
      .then((txt) => {
        const parsed = txt.trim().split('\n').filter(Boolean).map((l) => JSON.parse(l))
        setRows(parsed)
      })
      .catch((e) => setError(e.message))
  }, [season])

  const { byDate, dates } = useMemo(() => rows ? groupScored(rows) : { byDate: new Map(), dates: [] }, [rows])

  // Default to the latest date with games once data loads
  useEffect(() => {
    if (dates.length && !date) setDate(dates[dates.length - 1])
  }, [dates, date])

  // Resolve the display date synchronously so children never see null on
  // the first render (the useEffect that defaults it runs after render).
  // Safe-guarded for the dates-empty case which is caught by the early
  // return below.
  const resolvedDate = date || (dates.length ? dates[dates.length - 1] : null)
  const gamesToday = resolvedDate ? (byDate.get(resolvedDate) || []) : []
  const dayStats = useMemo(() => {
    if (!gamesToday.length) return null
    const n = gamesToday.length
    const mae = gamesToday.reduce((s, g) => s + g.latest.deltas.margin_miss, 0) / n
    const favs = gamesToday.filter((g) => g.latest.deltas.favorite_correct).length
    return { n, mae, favs }
  }, [gamesToday])

  if (error) {
    return (
      <div className="results-page">
        <h2>Results</h2>
        <p className="results-empty">
          Scored predictions aren't available yet for {season}. They'll appear after the next daily refresh.
        </p>
      </div>
    )
  }
  if (!rows) return <div className="results-page"><h2>Results</h2><p>Loading…</p></div>
  if (!dates.length) {
    return (
      <div className="results-page">
        <h2>Results</h2>
        <p className="results-empty">No scored predictions yet for {season}.</p>
      </div>
    )
  }


  return (
    <div className="results-page">
      <div className="results-head">
        <h2>Results</h2>
        <p className="results-sub">
          Pregame predictions vs actual outcomes. Click a game for per-player predicted vs actual.
          {' '}<span className="results-legend">
            <span className="results-legend-swatch" style={{ background: 'var(--accent, #e03a3e)', opacity: 0.4 }} />80% prediction interval
            <span className="results-legend-divider">·</span>
            <span className="results-legend-tick" />predicted
            <span className="results-legend-divider">·</span>
            <span className="results-legend-diamond">◆</span>actual
          </span>
        </p>
      </div>

      <DayPicker date={resolvedDate} dates={dates} onChange={setDate} />

      {dayStats && (
        <div className="results-daystats">
          <span>{dayStats.n} game{dayStats.n === 1 ? '' : 's'}</span>
          <span className="results-daystats-sep">·</span>
          <span>MAE <strong>{dayStats.mae.toFixed(1)}</strong></span>
          <span className="results-daystats-sep">·</span>
          <span>favorite correct <strong>{dayStats.favs}/{dayStats.n}</strong></span>
        </div>
      )}

      <div className="results-list">
        {gamesToday.length === 0
          ? <p className="results-empty">No games on this date.</p>
          : gamesToday.map((g) => (
              <GameRow
                key={g.game_id}
                game={g}
                expanded={expanded.has(g.game_id)}
                onToggle={() => {
                  setExpanded((prev) => {
                    const n = new Set(prev)
                    if (n.has(g.game_id)) n.delete(g.game_id); else n.add(g.game_id)
                    return n
                  })
                }}
              />
            ))}
      </div>
    </div>
  )
}
