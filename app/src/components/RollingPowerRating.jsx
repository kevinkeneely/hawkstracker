import { useEffect, useMemo, useState } from 'react'
import { LineChart, Line, YAxis, XAxis, Tooltip, ReferenceLine, ResponsiveContainer, CartesianGrid } from 'recharts'
import { BASE_RATING, uniqueGames, runSeason, carryOver, ratingHistoryByDate, ranksOf, expectedHome } from '../lib/elo'

/**
 * Rolling Power Rating — 538-style NBA ELO.
 *
 * Methodology (see lib/elo.js for formulas):
 *   - Run ELO across all of 2025-26's games → end-of-season ratings
 *   - Carry over 75% of that into 2026-27 starting ratings
 *   - Walk 2026-27 games chronologically, snapshotting per-date ratings
 *   - Render:
 *       Header: current ELO, rank, change since last week, expected win% vs avg
 *       Chart:  Hawks' ELO line over the season with league median reference
 *
 * All computed in the browser from the already-published league_team_games
 * files. No new pipeline work — this rides on the data layer we shipped in
 * step 3 of the Advanced Metrics plan.
 */

const CURRENT_SEASON = '2026-27'
const PRIOR_SEASON = '2025-26'

// Given "2025-26", return "2024-25". Used when the component renders a
// historical season — ELO carryover baseline comes from the prior
// season's final file (if it exists; falls back to fresh-start when not).
function priorSeasonOf(s) {
  const m = /^(\d{4})-(\d{2})$/.exec(s || '')
  if (!m) return null
  const startYear = parseInt(m[1], 10)
  return `${startYear - 1}-${String((startYear) % 100).padStart(2, '0')}`
}
const HAWKS_ID = 1610612737

// Milliseconds in a 7-day span — used for the "last week" header callout.
const ONE_WEEK_MS = 7 * 24 * 60 * 60 * 1000

function elo1(n) { return n == null ? '—' : Math.round(n).toLocaleString() }
function pct0(n) { return n == null ? '—' : `${Math.round(n * 100)}%` }

/**
 * Pick the rating-history snapshot closest to N days before `fromDate`
 * (but not after). Used for the "change since last week" delta.
 */
function snapshotNear(history, fromDate, daysAgo) {
  const target = new Date(fromDate).getTime() - daysAgo * 24 * 60 * 60 * 1000
  let best = null
  for (const snap of history) {
    const t = new Date(snap.date).getTime()
    if (t > target) break
    best = snap
  }
  return best
}

export default function RollingPowerRating({ teamId = HAWKS_ID, teamName = 'Hawks', season = CURRENT_SEASON } = {}) {
  const [games25, setGames25] = useState(null)
  const [games26, setGames26] = useState(null)
  const [stats, setStats] = useState(null)  // for tricode lookup
  const [error, setError] = useState(null)

  useEffect(() => {
    let cancelled = false
    const prior = priorSeasonOf(season)
    // Per-fetch .catch() so that one missing file (e.g. prior season not on
    // disk, OR dev server returning the SPA fallback HTML for a 404 instead
    // of a real 404) doesn't reject the whole Promise.all and silently flip
    // the component to the error-null state via the outer .catch.
    const safeFetch = (url) =>
      fetch(url)
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null)
    Promise.all([
      prior ? safeFetch(`/league_team_games-${prior}.json`) : Promise.resolve(null),
      safeFetch(`/league_team_games-${season}.json`),
      safeFetch(`/league_team_stats-${season}.json`),
    ])
      .then(([g25, g26, s]) => {
        if (cancelled) return
        setGames25(g25?.games_by_team || null)
        setGames26(g26?.games_by_team || null)
        setStats(s || null)
      })
      .catch((e) => { if (!cancelled) setError(e.message) })
    return () => { cancelled = true }
  }, [season])

  const data = useMemo(() => {
    // Current-season games + league stats are required. Prior-season games
    // are optional — when the prior season's file doesn't exist on disk
    // (e.g. rendering a historical season whose predecessor pre-dates the
    // pipeline), we start the ELO fresh with no carryover baseline. Hawks
    // 2025-26 is the first such case: league_team_games-2024-25.json isn't
    // on disk, so games25 arrives as null — handle that cleanly rather than
    // silent-rendering nothing.
    if (!games26 || !stats) return null
    // 1. End-of-prior-season ratings (empty if prior data is missing)
    const games25list = games25 ? uniqueGames(games25) : []
    const final25 = games25list.length ? runSeason(games25list, {}) : {}
    // 2. Carry 75% into this season's starting ratings (empty carry when no prior)
    const start26 = carryOver(final25)
    // 3. Walk 2026-27 games and snapshot per date
    const games26list = uniqueGames(games26)
    const { history, finalRatings } = ratingHistoryByDate(games26list, start26)
    // 4. Add a "day zero" baseline snapshot so the chart starts at the
    //    carryover value rather than jumping from nothing on game 1
    if (games26list.length > 0 && history.length > 0) {
      const firstDate = games26list[0].date
      const dayBefore = new Date(firstDate)
      dayBefore.setDate(dayBefore.getDate() - 1)
      const iso = dayBefore.toISOString().slice(0, 10)
      history.unshift({ date: iso, ratings: { ...start26 } })
    }
    return { history, finalRatings, startRatings: start26 }
  }, [games25, games26, stats])

  if (error) return null
  if (!data) {
    return (
      <section className="rpr-section">
        <header className="rpr-head">
          <h3 className="rpr-title">Rolling Power Rating</h3>
          <p className="rpr-sub">Loading ELO…</p>
        </header>
      </section>
    )
  }

  const { history, finalRatings, startRatings } = data
  const idToTri = Object.fromEntries(stats.teams.map((t) => [t.id, t.tricode]))

  // Header values
  const currentElo = finalRatings[teamId]
  const startingElo = startRatings[teamId]
  const ranks = ranksOf(finalRatings)
  const currentRank = ranks[teamId]
  const totalTeams = Object.keys(finalRatings).length

  const latestDate = history[history.length - 1]?.date
  const weekAgoSnap = latestDate ? snapshotNear(history, latestDate, 7) : null
  const weekAgoRanks = weekAgoSnap ? ranksOf(weekAgoSnap.ratings) : null
  const weekAgoElo = weekAgoSnap?.ratings[teamId]
  const weekAgoRank = weekAgoRanks?.[teamId]
  const rankChange = weekAgoRank != null ? weekAgoRank - currentRank : null  // positive = climbed
  const eloChange = weekAgoElo != null ? currentElo - weekAgoElo : null

  // Expected win% vs an average team on neutral court (HCA = 0):
  //   expectedHome treats the first arg as home with +100 HCA. For a
  //   neutral-court expectation, call it with hawks as the "away" team so
  //   the +100 goes to the opposing side — nope, that reverses meaning.
  //   Cleaner: compute directly without HCA.
  const expVsAvg = 1 / (1 + Math.pow(10, -(currentElo - BASE_RATING) / 400))

  // Chart data — flatten to { date, hawks_elo, median_elo }
  const chartData = history.map((snap) => {
    const vals = Object.values(snap.ratings)
    const sorted = [...vals].sort((a, b) => a - b)
    const mid = sorted.length % 2 === 0
      ? (sorted[sorted.length / 2 - 1] + sorted[sorted.length / 2]) / 2
      : sorted[(sorted.length - 1) / 2]
    return {
      date: snap.date,
      teamRating: snap.ratings[teamId],
      median: mid,
    }
  })

  // Only use rows where Hawks have an ELO (defensive: drop any pre-game
  // snapshots missing the team) — otherwise undefined values can poison
  // the YAxis domain auto-computation.
  const seriesRows = chartData.filter((d) => d.teamRating != null && d.median != null)
  const seasonHigh = Math.max(...seriesRows.map((d) => d.teamRating))
  const seasonLow = Math.min(...seriesRows.map((d) => d.teamRating))

  // Explicit Y-axis domain + ticks. Round outward to the nearest 25 ELO so
  // the gridlines sit on readable values (1500, 1525, 1550, ...). Without
  // explicit ticks, recharts was auto-generating 8-digit garbage labels on
  // this dataset — this guarantees clean integer output.
  const allValues = seriesRows.flatMap((d) => [d.teamRating, d.median])
  const yMinRaw = Math.min(...allValues, BASE_RATING)
  const yMaxRaw = Math.max(...allValues, BASE_RATING)
  const yMin = Math.floor((yMinRaw - 20) / 25) * 25
  const yMax = Math.ceil((yMaxRaw + 20) / 25) * 25
  const yTickStep = (yMax - yMin) > 150 ? 50 : 25
  const yTicks = []
  for (let v = yMin; v <= yMax; v += yTickStep) yTicks.push(v)

  // Current top-5 by ELO for context (used in tooltip / league strip V2)
  const topFive = Object.entries(finalRatings)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 5)
    // id kept so the current-team highlight below can compare it to teamId.
    .map(([id, elo]) => ({ id, tri: idToTri[id] || '?', elo: Math.round(elo) }))

  return (
    <section className="rpr-section">
      <header className="rpr-head">
        <div>
          <h3 className="rpr-title">Rolling Power Rating</h3>
          <p className="rpr-sub">
            FiveThirtyEight-style ELO — margin-weighted, opponent-adjusted,
            with 75% carryover from 2025-26.
          </p>
        </div>
      </header>

      <div className="rpr-kpis">
        <div className="rpr-kpi">
          <span className="rpr-kpi-label">Current ELO</span>
          <span className="rpr-kpi-value">{elo1(currentElo)}</span>
          {eloChange != null && (
            <span className={`rpr-kpi-delta ${eloChange >= 0 ? 'is-up' : 'is-down'}`}>
              {eloChange >= 0 ? '▲' : '▼'} {Math.abs(Math.round(eloChange))} since last week
            </span>
          )}
        </div>
        <div className="rpr-kpi">
          <span className="rpr-kpi-label">League rank</span>
          <span className="rpr-kpi-value">#{currentRank}<span className="rpr-kpi-sub"> of {totalTeams}</span></span>
          {rankChange != null && rankChange !== 0 && (
            <span className={`rpr-kpi-delta ${rankChange > 0 ? 'is-up' : 'is-down'}`}>
              {rankChange > 0 ? '▲' : '▼'} {Math.abs(rankChange)} spot{Math.abs(rankChange) === 1 ? '' : 's'}
            </span>
          )}
        </div>
        <div className="rpr-kpi">
          <span className="rpr-kpi-label">Win% vs avg team</span>
          <span className="rpr-kpi-value">{pct0(expVsAvg)}</span>
          <span className="rpr-kpi-sub-text">on neutral court</span>
        </div>
        <div className="rpr-kpi">
          <span className="rpr-kpi-label">Season range</span>
          <span className="rpr-kpi-value">{elo1(seasonLow)}–{elo1(seasonHigh)}</span>
          <span className="rpr-kpi-sub-text">started {elo1(startingElo)}</span>
        </div>
      </div>

      <div className="rpr-chart" style={{ height: 240 }}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={seriesRows} margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
            <CartesianGrid stroke="var(--border)" strokeDasharray="2 3" vertical={false} />
            <XAxis
              dataKey="date"
              tick={{ fontSize: 11, fill: 'var(--text-dim)' }}
              tickFormatter={(d) => {
                // 2026-11-13 → "Nov 13". More scannable than "11/13"
                // because month letters anchor the eye.
                const [, m, day] = d.split('-')
                const MONTHS = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec']
                return `${MONTHS[+m - 1]} ${+day}`
              }}
              minTickGap={48}
              tickMargin={6}
            />
            <YAxis
              tick={{ fontSize: 11, fill: 'var(--text-dim)' }}
              domain={[yMin, yMax]}
              ticks={yTicks}
              tickFormatter={(v) => Math.round(v).toLocaleString()}
              width={56}
              tickMargin={4}
              allowDecimals={false}
            />
            <ReferenceLine y={BASE_RATING} stroke="var(--text)" strokeOpacity={0.35} strokeDasharray="3 4"
                           label={{ value: 'Avg', position: 'right', fill: 'var(--text-dim)', fontSize: 10 }} />
            <Line type="monotone" dataKey="median" stroke="var(--text)" strokeOpacity={0.35}
                  strokeWidth={1.5} dot={false} isAnimationActive={false} name="League median" />
            <Line type="monotone" dataKey="teamRating" stroke="#e03a3e" strokeWidth={2.25}
                  dot={false} activeDot={{ r: 3, fill: '#e03a3e' }} isAnimationActive={false}
                  name={teamName} />
            <Tooltip
              content={({ active, payload, label }) => {
                if (!active || !payload?.length) return null
                const teamElo = payload.find((p) => p.dataKey === 'teamRating')?.value
                const median = payload.find((p) => p.dataKey === 'median')?.value
                const [y, m, day] = label.split('-')
                return (
                  <div className="rpr-tooltip">
                    <div className="rpr-tt-date">{+m}/{+day}/{y.slice(2)}</div>
                    <div className="rpr-tt-row">
                      <span className="rpr-tt-sw" style={{ background: '#e03a3e' }} />
                      {teamName} <strong>{Math.round(teamElo)}</strong>
                    </div>
                    <div className="rpr-tt-row rpr-tt-dim">
                      <span className="rpr-tt-sw rpr-tt-sw-median" />
                      League median <strong>{Math.round(median)}</strong>
                    </div>
                  </div>
                )
              }}
              cursor={{ stroke: 'var(--border)', strokeWidth: 1 }}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>

      <div className="rpr-footer">
        <span className="rpr-footer-label">Top 5 right now:</span>
        {topFive.map((t, i) => (
          <span key={t.tri} className={`rpr-pill ${t.id === String(teamId) ? 'is-hawks' : ''}`}>
            #{i + 1} {t.tri} <span className="rpr-pill-elo">{t.elo}</span>
          </span>
        ))}
      </div>
    </section>
  )
}
