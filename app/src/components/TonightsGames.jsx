/**
 * TonightsGames — upcoming-week game strip for the league home.
 *
 * Opened Dec 14, 2026 as the fourth and final widget of Session 4 (see
 * claude/handoff-dec14-session4-widgets.md). Reads
 * app/public/league_schedule-<SEASON>.json which is per-team; this widget
 * flattens + dedupes by game_id, keeps only scheduled games in the next
 * 7 days, and groups them by date under day headers.
 *
 * Card contents: away logo @ home logo + tipoff time.
 * Click a card: /games/<game_id> — BoxScorePage renders the upcoming-game
 * preview (per post-launch-followups #32 Session 3) so the click leads
 * somewhere real even before tipoff.
 *
 * v1 skips: broadcast networks, live scores (per plan). An in-progress
 * game would show score + quarter; we don't surface that yet.
 */
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useActiveTeam } from '../contexts/TeamContext'
import TeamLogo from './TeamLogo'
import { TRICODE_TO_TEAM_ID } from '../lib/teamIds'
import useLiveScoreboard from '../lib/useLiveScoreboard'

const WINDOW_DAYS = 7

export default function TonightsGames({ season }) {
  const { activeTricode } = useActiveTeam()
  const [scheduleData, setScheduleData] = useState(null)
  const [error, setError] = useState(null)
  // Live scores for any games happening today (polls NBA.com every 30s).
  // Overlay keyed by game_id — scheduled games unaffected, live/final
  // games get their current score + status text.
  const { byGameId: liveByGameId } = useLiveScoreboard()

  useEffect(() => {
    if (!season) return
    setScheduleData(null)
    setError(null)
    fetch(`/league_schedule-${season}.json`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error('not available'))))
      .then(setScheduleData)
      .catch((e) => setError(e.message))
  }, [season])

  const { byDate, totalCount } = useMemo(
    () => buildUpcomingByDate(scheduleData, WINDOW_DAYS),
    [scheduleData],
  )

  if (error) {
    return (
      <div className="tonights-games">
        <h3 className="widget-title">Tonight's Games</h3>
        <p className="widget-empty">Schedule unavailable.</p>
      </div>
    )
  }
  if (!scheduleData) {
    return (
      <div className="tonights-games">
        <h3 className="widget-title">Tonight's Games</h3>
        <p className="widget-empty">Loading schedule…</p>
      </div>
    )
  }

  if (totalCount === 0) {
    return (
      <div className="tonights-games">
        <h3 className="widget-title">Tonight's Games</h3>
        <p className="widget-sub">Next {WINDOW_DAYS} days</p>
        <p className="widget-empty">No games this week.</p>
      </div>
    )
  }

  return (
    <div className="tonights-games">
      <h3 className="widget-title">Tonight's Games</h3>
      <p className="widget-sub">Next {WINDOW_DAYS} days</p>
      <div className="tonights-games-scroll">
        {byDate.map(({ date, label, games }) => (
          <section key={date} className="tg-day">
            <h4 className="tg-day-label">{label}</h4>
            <div className="tg-day-cards">
              {games.map((g) => (
                <GameCard
                  key={g.game_id}
                  game={g}
                  live={liveByGameId.get(g.game_id)}
                  activeTricode={activeTricode}
                />
              ))}
            </div>
          </section>
        ))}
      </div>
    </div>
  )
}

function GameCard({ game, live, activeTricode }) {
  const isActive =
    activeTricode === game.home_tricode || activeTricode === game.away_tricode
  // Prefer the NBA live overlay when we have one for this game; fall back
  // to the schedule file's static status + scores for games the overlay
  // doesn't cover.
  const status = live?.status ?? game.status_code
  const awayScore = live?.away?.score ?? (game.status_code !== 1 ? game.away_score : null)
  const homeScore = live?.home?.score ?? (game.status_code !== 1 ? game.home_score : null)
  const isLive = status === 2
  const isFinal = status === 3
  const isScheduled = !isLive && !isFinal
  const awayWon = isFinal && awayScore > homeScore
  const homeWon = isFinal && homeScore > awayScore

  let statusText
  if (isLive) statusText = live?.statusText || formatLiveStatus(live)
  else if (isFinal) statusText = 'Final'
  else statusText = game.tipoff

  const title = isLive || isFinal
    ? `${game.away_tricode} ${awayScore} @ ${game.home_tricode} ${homeScore} · ${statusText}`
    : `${game.away_tricode} @ ${game.home_tricode} · ${game.tipoff}`

  return (
    <Link
      to={`/games/${game.game_id}`}
      className={`tg-card${isActive ? ' tg-card-active' : ''}${isLive ? ' tg-card-live' : ''}`}
      title={title}
    >
      <div className="tg-card-matchup">
        <div className={`tg-card-team ${awayWon ? 'tg-card-winner' : ''}`}>
          <TeamLogo teamId={TRICODE_TO_TEAM_ID[game.away_tricode]} size={24} />
          <span className="tg-card-tri">{game.away_tricode}</span>
          {(isLive || isFinal) && (
            <span className="tg-card-score">{awayScore}</span>
          )}
        </div>
        <span className="tg-card-at">{(isLive || isFinal) ? '–' : '@'}</span>
        <div className={`tg-card-team ${homeWon ? 'tg-card-winner' : ''}`}>
          <TeamLogo teamId={TRICODE_TO_TEAM_ID[game.home_tricode]} size={24} />
          <span className="tg-card-tri">{game.home_tricode}</span>
          {(isLive || isFinal) && (
            <span className="tg-card-score">{homeScore}</span>
          )}
        </div>
      </div>
      <div className="tg-card-footer">
        {isLive && <span className="tg-card-live-badge">LIVE</span>}
        <span className={`tg-card-time ${isFinal ? 'tg-card-final-text' : ''}`}>{statusText}</span>
        {isScheduled && game.broadcasts && game.broadcasts.length > 0 && game.broadcasts.map((b) => (
          <span key={b} className="tg-card-broadcast">{b}</span>
        ))}
      </div>
    </Link>
  )
}

function formatLiveStatus(live) {
  if (!live) return ''
  const q = live.period ? `Q${live.period}` : ''
  const clock = parseIsoClock(live.gameClock)
  return [q, clock].filter(Boolean).join(' ')
}

function parseIsoClock(iso) {
  if (!iso) return ''
  const m = /PT(\d+)M([\d.]+)S/.exec(iso)
  if (!m) return ''
  const mins = parseInt(m[1], 10)
  const secs = Math.floor(parseFloat(m[2]))
  return `${mins}:${String(secs).padStart(2, '0')}`
}

/**
 * Flatten schedules_by_team into a deduped list of upcoming games grouped
 * by date.
 *
 * Each game appears twice in the source — once under each team — with
 * `home_away` describing the perspective of that team. We dedupe on
 * game_id and use the two entries to derive the home/away tricodes.
 */
function buildUpcomingByDate(scheduleData, windowDays) {
  if (!scheduleData?.schedules_by_team) return { byDate: [], totalCount: 0 }
  const today = startOfDay(new Date())
  const horizon = new Date(today)
  horizon.setDate(horizon.getDate() + windowDays)

  const seen = new Map() // game_id -> game
  for (const [teamIdStr, teamsched] of Object.entries(scheduleData.schedules_by_team)) {
    const ownTricode = tricodeForId(Number(teamIdStr))
    if (!ownTricode) continue  // 50015 and other non-team keys in the file
    const games = teamsched?.games || []
    for (const g of games) {
      // Keep scheduled games (code 1) in the next 7 days, and ALSO today's
      // live (code 2) and final (code 3) games so their scores appear
      // alongside upcoming tipoffs. Older final games fall off naturally
      // via the date check.
      const d = parseLocalDate(g.date)
      if (!d || d < today || d >= horizon) continue
      if (g.status_code !== 1) {
        const isToday = d.getTime() === today.getTime()
        if (!isToday) continue
      }

      const existing = seen.get(g.game_id) || {
        game_id: g.game_id,
        date: g.date,
        tipoff: g.status,
        status_code: g.status_code,
        broadcasts: g.broadcasts || [],
      }
      // Fill home/away from whichever perspective we're currently reading.
      // Also capture scores from the schedule file — used as the fallback
      // when the NBA live overlay doesn't have this game (e.g. finals from
      // earlier today after NBA's today-scoreboard rolls over at midnight).
      if (g.home_away === 'home') {
        existing.home_tricode = ownTricode
        existing.away_tricode = g.opp_tricode
        existing.home_score = g.team_score
        existing.away_score = g.opp_score
      } else {
        existing.away_tricode = ownTricode
        existing.home_tricode = g.opp_tricode
        existing.away_score = g.team_score
        existing.home_score = g.opp_score
      }
      seen.set(g.game_id, existing)
    }
  }

  // Drop any games where we couldn't derive both tricodes (shouldn't happen
  // but be defensive).
  const games = Array.from(seen.values()).filter((g) => g.home_tricode && g.away_tricode)
  // Sort by date, then by tipoff time string (lexical "7:00 pm" < "9:00 pm"
  // works fine within a single day for our purposes).
  games.sort((a, b) => a.date.localeCompare(b.date) || (a.tipoff || '').localeCompare(b.tipoff || ''))

  // Group by date in order.
  const groupMap = new Map()
  for (const g of games) {
    if (!groupMap.has(g.date)) groupMap.set(g.date, [])
    groupMap.get(g.date).push(g)
  }
  const byDate = Array.from(groupMap.entries()).map(([date, dayGames]) => ({
    date,
    label: dateLabel(date, today),
    games: dayGames,
  }))

  return { byDate, totalCount: games.length }
}

function tricodeForId(teamId) {
  for (const [tri, id] of Object.entries(TRICODE_TO_TEAM_ID)) {
    if (id === teamId) return tri
  }
  return null
}

function parseLocalDate(ymd) {
  // "2026-12-14" → Date at local midnight (avoids UTC-shift bugs)
  if (!ymd) return null
  const [y, m, d] = ymd.split('-').map(Number)
  if (!y || !m || !d) return null
  return new Date(y, m - 1, d)
}

function startOfDay(d) {
  const out = new Date(d)
  out.setHours(0, 0, 0, 0)
  return out
}

function dateLabel(ymd, today) {
  const d = parseLocalDate(ymd)
  if (!d) return ymd
  const diffDays = Math.round((d - today) / (1000 * 60 * 60 * 24))
  if (diffDays === 0) return 'Today'
  if (diffDays === 1) return 'Tomorrow'
  return d.toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' })
}
