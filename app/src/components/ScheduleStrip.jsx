import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useActiveTeam } from '../contexts/TeamContext'

function formatGameDate(iso) {
  if (!iso) return ''
  const d = new Date(iso + 'T12:00:00')
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
}

export default function ScheduleStrip({ season }) {
  const { activeTeamId, activeTricode } = useActiveTeam()
  const [schedule, setSchedule] = useState(null)
  const [error, setError] = useState(null)
  const stripRef = useRef(null)

  useEffect(() => {
    if (!season || !activeTeamId) return
    setSchedule(null)
    setError(null)
    // league_schedule-<season>.json carries every team's games in one file,
    // keyed by team_id (as string) under schedules_by_team. We pull just
    // the active team's slice here.
    fetch(`/league_schedule-${season}.json`)
      .then((r) => {
        if (!r.ok) throw new Error(`Failed to load league_schedule-${season}.json (${r.status})`)
        return r.json()
      })
      .then((file) => {
        const teamEntry = file?.schedules_by_team?.[String(activeTeamId)]
        if (!teamEntry) {
          setError(`No schedule found for ${activeTricode}`)
          return
        }
        setSchedule({ season: file.season, games: teamEntry.games || [] })
      })
      .catch((e) => setError(e.message))
  }, [season, activeTeamId, activeTricode])

  // Auto-scroll to center today's game (or next upcoming) once chips render
  useLayoutEffect(() => {
    if (!schedule || !stripRef.current) return
    const todayChip = stripRef.current.querySelector('[data-today="true"]')
    if (!todayChip) return
    const strip = stripRef.current
    strip.scrollLeft =
      todayChip.offsetLeft - strip.clientWidth / 2 + todayChip.clientWidth / 2
  }, [schedule])

  if (error) {
    return <div className="schedule-strip-error">Schedule unavailable.</div>
  }
  if (!schedule) return null

  const games = schedule.games || []
  if (games.length === 0) {
    return (
      <div className="schedule-strip-empty">
        No games scheduled yet this season.
      </div>
    )
  }

  // Find the first upcoming game (or today's). If all games are in the past,
  // the last game marks "today".
  const todayIso = new Date().toISOString().split('T')[0]
  let todayIdx = games.findIndex((g) => g.date >= todayIso)
  if (todayIdx === -1) todayIdx = games.length - 1

  return (
    <div className="schedule-strip" ref={stripRef}>
      <div className="schedule-strip-track">
        {games.map((g, i) => (
          <GameChip
            key={g.game_id}
            game={g}
            isToday={i === todayIdx}
            boxScoresAvailable={activeTricode === 'ATL'}
          />
        ))}
      </div>
    </div>
  )
}

function GameChip({ game, isToday, boxScoresAvailable }) {
  const upcoming = game.status_code !== 3
  const won =
    !upcoming &&
    game.team_score != null &&
    game.opp_score != null &&
    game.team_score > game.opp_score
  const vsAt = game.home_away === 'home' ? 'vs' : '@'

  let cls = 'game-chip'
  if (upcoming) cls += ' upcoming'
  else cls += won ? ' won' : ' lost'
  if (isToday) cls += ' today'

  const chipInner = (
    <>
      <div className="game-chip-date">{formatGameDate(game.date)}</div>
      <div className="game-chip-matchup">
        <span className="game-chip-vsat">{vsAt}</span>
        <span className="game-chip-opp">{game.opp_tricode}</span>
      </div>
      {upcoming ? (
        <div className="game-chip-score game-chip-upcoming-text">
          {game.status || '—'}
        </div>
      ) : (
        <div className="game-chip-score">
          <span className="game-chip-result">{won ? 'W' : 'L'}</span>{' '}
          {game.team_score}-{game.opp_score}
        </div>
      )}
    </>
  )

  // Non-Hawks teams don't have box scores on disk yet (pipeline is still
  // Hawks-only for /boxscores/*.json). Render the chip as a non-clickable
  // div with a tooltip rather than a Link that lands on "Box score
  // unavailable". League-wide box score backfill is a separate pipeline
  // session planned for Phase 2.
  if (!boxScoresAvailable) {
    return (
      <div
        className={`${cls} no-link`}
        data-today={isToday ? 'true' : undefined}
        title="Box scores for non-Hawks games are not yet available"
      >
        {chipInner}
      </div>
    )
  }

  return (
    <Link
      to={`/games/${game.game_id}`}
      className={cls}
      data-today={isToday ? 'true' : undefined}
    >
      {chipInner}
    </Link>
  )
}