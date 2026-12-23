import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import TrendSparkline from './TrendSparkline'
import InfoTip from './InfoTip'
import { PLAYER_STATS } from '../pages/TrendsPage'

// Look up the Trends tab's attempt-weighted aggregator for a given stat key,
// so Hot & Cold's season + last-5 numbers match the Trends tab exactly.
// Percentages (FG% / 3P% / eFG% / TS%) must sum makes and attempts across
// games, NOT average per-game percentages — a simple mean reads 0/0 nights
// as 0% and drags the season number down.
const AGG_BY_KEY = Object.fromEntries(
  PLAYER_STATS.map((s) => [s.key, s.aggregate]),
)

/**
 * Hot & Cold — top 3 hottest + bottom 3 coldest players on one shooting
 * stat, by Last-5-games avg vs season avg. Team-scoped (reads the team
 * game-logs file passed in from InsightsPage).
 *
 * V2 (Dec 16, 2026 — Kevin's restructure): switched from 8-stat cross-stat
 * ranking to 4 toggleable shooting stats (FG% / 3P% / eFG% / TS%), with
 * each toggle showing a dedicated 3-hot + 3-cold view. League-wide
 * leaderboard version parked for the forthcoming home page.
 */

// Only shooting stats now — order matters, FG% is the default (leftmost).
const WATCH_STATS = [
  { key: 'fg_pct',  label: 'FG%',  format: 'pct', skipKey: 'fga'  },
  { key: 'fg3_pct', label: '3P%',  format: 'pct', skipKey: 'fg3a' },
  { key: 'efg_pct', label: 'eFG%', format: 'pct', skipKey: 'fga'  },
  { key: 'ts_pct',  label: 'TS%',  format: 'pct', skipKey: 'fga'  },
]

const WINDOW = 5
const MIN_GAMES = 3        // need this many games played to be eligible
const MIN_WINDOW_GAMES = 3 // need this many of the last 5 to have real attempts

// Season-games qualifier. The floor scales with how far along the season
// is, so we don't give a 1-of-1 shooter the hot spot. For the current
// season we start at 250 min (~12-13 rotation games) and REVISIT as the
// season progresses — bump to 500 around the ~30-game mark, then 1000
// by the all-star break. Completed seasons get a 1000-min floor (~12
// min/game across 82 games = real rotation player). Add an entry to
// MIN_MINUTES_BY_SEASON when a season closes out.
const MIN_MINUTES_DEFAULT = 250
const MIN_MINUTES_BY_SEASON = {
  '2025-26': 1000,
}
function minMinutesFor(season) {
  return MIN_MINUTES_BY_SEASON[season] ?? MIN_MINUTES_DEFAULT
}

function mean(xs) {
  if (!xs.length) return null
  return xs.reduce((a, b) => a + b, 0) / xs.length
}

function sumMinutes(games) {
  let total = 0
  for (const g of games) total += Number(g.min) || 0
  return total
}

/**
 * For one stat, compute every eligible player's { seasonAvg, windowAvg,
 * delta }. Returns an array sorted descending by delta (hot first,
 * cold last).
 */
function computeForStat(players, stat, minMinutes) {
  const agg = AGG_BY_KEY[stat.key]
  const out = []
  for (const p of players) {
    const games = p.games || []
    if (games.length < MIN_GAMES) continue
    if (sumMinutes(games) < minMinutes) continue

    const window = games.slice(-WINDOW)

    const eligibleSeason = games.filter(
      (g) => g[stat.key] != null && (!stat.skipKey || g[stat.skipKey] > 0),
    )
    const eligibleWindow = window.filter(
      (g) => g[stat.key] != null && (!stat.skipKey || g[stat.skipKey] > 0),
    )
    if (eligibleSeason.length < MIN_GAMES) continue
    if (eligibleWindow.length < MIN_WINDOW_GAMES) continue

    const seasonAvg = agg ? agg(games) : mean(eligibleSeason.map((g) => g[stat.key]))
    const windowAvg = agg ? agg(window) : mean(eligibleWindow.map((g) => g[stat.key]))
    if (seasonAvg == null || windowAvg == null) continue

    const delta = windowAvg - seasonAvg
    out.push({ player: p, stat, seasonAvg, windowAvg, delta })
  }
  // Sort hot → cold (largest positive delta first).
  out.sort((a, b) => b.delta - a.delta)
  return out
}

function formatValue(v, format) {
  if (v == null) return '—'
  if (format === 'pct') return `${(v * 100).toFixed(1)}%`
  return v.toFixed(1)
}

function formatDelta(delta, format) {
  if (delta == null) return '—'
  const sign = delta > 0 ? '+' : ''
  if (format === 'pct') return `${sign}${(delta * 100).toFixed(1)}pp`
  return `${sign}${delta.toFixed(1)}`
}

function FormWatchCard({ callout }) {
  const { player, stat, seasonAvg, windowAvg, delta } = callout
  const isHot = delta > 0
  const stateClass = isHot ? 'form-watch-hot' : 'form-watch-cold'
  const sparkColor = isHot ? 'var(--rank-good-text)' : 'var(--rank-bad-text)'
  const series = (player.games || []).map((g) => ({
    value: stat.skipKey && !(g[stat.skipKey] > 0) ? null : g[stat.key],
    date: g.date,
    opp_tricode: g.opp_tricode,
    home_away: g.home_away,
  }))
  return (
    <Link
      to={`/players/${player.id}?tab=game-logs`}
      className={`form-watch-card ${stateClass}`}
    >
      <div className="form-watch-card-head">
        <span className="form-watch-player">{player.name}</span>
        <span className="form-watch-stat">{stat.label}</span>
      </div>
      <div className="form-watch-values">
        <div className="form-watch-pair">
          <span className="form-watch-pair-label">LAST {WINDOW}</span>
          <strong className="form-watch-pair-value">
            {formatValue(windowAvg, stat.format)}
          </strong>
        </div>
        <div className="form-watch-pair">
          <span className="form-watch-pair-label">SEASON</span>
          <strong className="form-watch-pair-value form-watch-pair-season">
            {formatValue(seasonAvg, stat.format)}
          </strong>
        </div>
        <span className={`form-watch-delta ${isHot ? 'is-hot' : 'is-cold'}`}>
          {isHot ? '▲' : '▼'} {formatDelta(delta, stat.format).replace(/^[+-]/, '')}
        </span>
      </div>
      <TrendSparkline
        games={series}
        windowSize={WINDOW}
        format={stat.format}
        color={sparkColor}
        height={36}
      />
    </Link>
  )
}

export default function FormWatchRow({ gameLogs, teamTricodes, picked, onPick, nicknameFor, season }) {
  const [activeKey, setActiveKey] = useState(WATCH_STATS[0].key)
  const activeStat = WATCH_STATS.find((s) => s.key === activeKey) || WATCH_STATS[0]

  const players = gameLogs?.players || []
  const minMinutes = minMinutesFor(season)
  const ranked = useMemo(
    () => computeForStat(players, activeStat, minMinutes),
    [players, activeStat, minMinutes],
  )

  // Top 3 hot (positive deltas) and bottom 3 cold (negative deltas). If a
  // side has fewer than 3, render fewer — no backfill from the other side
  // (that would misrepresent "coldest").
  const hot = ranked.filter((c) => c.delta > 0).slice(0, 3)
  const cold = ranked.filter((c) => c.delta < 0).slice(-3).reverse()

  if (!gameLogs?.players) return null

  return (
    <section className="form-watch-section">
      <div className="form-watch-head">
        <h3 className="rc-title">
          Trending Players
          <InfoTip label="About Trending Players">
            Shows players whose shooting has most <strong>changed</strong> over
            their last 5 games vs their season average — not the absolute best
            or worst shooters. A player at 70% all year who shoots 70% in their
            last 5 won't appear; this widget surfaces movement, not leaders.
            Min 250 minutes on the season.
          </InfoTip>
        </h3>
        <span className="form-watch-sub">Last {WINDOW} games vs season</span>
      </div>
      {teamTricodes && teamTricodes.length > 0 && (
        <div className="insights-pill-row form-watch-pill-row" role="tablist" aria-label="Filter Trending Players by team">
          {teamTricodes.map((tc) => (
            <button
              key={tc}
              type="button"
              role="tab"
              aria-selected={tc === picked}
              className={`insights-pill${tc === picked ? ' active' : ''}`}
              onClick={() => onPick && onPick(tc)}
              title={nicknameFor ? nicknameFor(tc) : tc}
            >
              {tc}
            </button>
          ))}
        </div>
      )}
      <div className="league-standings-toggle form-watch-toggle">
        {WATCH_STATS.map((s) => (
          <button
            key={s.key}
            type="button"
            className={`lsw-toggle-btn${s.key === activeKey ? ' is-active' : ''}`}
            onClick={() => setActiveKey(s.key)}
          >
            {s.label}
          </button>
        ))}
      </div>
      {hot.length === 0 && cold.length === 0 ? (
        <p className="form-watch-empty">
          Not enough qualifying players yet (min {minMinutes} minutes). Check back after a few more games.
        </p>
      ) : (
        <div className="form-watch-grid">
          {hot.length > 0 && (
            <div className="form-watch-col">
              <div className="form-watch-subhead">Hottest</div>
              <div className="form-watch-row">
                {hot.map((c) => (
                  <FormWatchCard key={`hot-${c.player.id}`} callout={c} />
                ))}
              </div>
            </div>
          )}
          {cold.length > 0 && (
            <div className="form-watch-col">
              <div className="form-watch-subhead">Coldest</div>
              <div className="form-watch-row">
                {cold.map((c) => (
                  <FormWatchCard key={`cold-${c.player.id}`} callout={c} />
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  )
}
