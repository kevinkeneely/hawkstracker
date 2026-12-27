import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { HAWKS_TEAM_ID, TEAM_ID_TO_TRICODE } from '../lib/teamIds'

/**
 * Matchup Preview — renders a head-to-head card for a team's next game.
 *
 * Generalized Dec 1 2026 (was Hawks-only; now accepts any `teamId`).
 * Default remains HAWKS_TEAM_ID so the existing HomePage call is unchanged.
 * TeamHomePage passes each team's own id to render that team's upcoming matchup.
 *
 * "Next game" = the first entry in the team's schedule whose status isn't Final.
 * Shows the full preview for that game every day until tip-off (per the
 * build-plan decision), so stats update as the opponent plays other games.
 *
 * Data (all current-season — 2026-27):
 *   Hawks (teamId === HAWKS_TEAM_ID):
 *     /schedule-<SEASON>.json         — Hawks schedule (existing file)
 *   Other teams:
 *     /league_schedule-<SEASON>.json  — per-team schedule, keyed by team_id
 *                                       (built by pipeline.transform_league_schedule)
 *   Shared:
 *     /league_team_stats-<SEASON>.json — 30-team Advanced + FTr snapshot
 *     /league_team_games-<SEASON>.json — per-team game log for recent form
 *
 * Caller decides whether to render this at all based on the active season
 * dropdown: current season only. Archived views hide it.
 */

const SEASON = '2026-27'
const RECENT = 5

function buildTricodeIndex(teams) {
  const idByTri = {}
  const teamByTri = {}
  for (const t of teams) {
    idByTri[t.tricode] = t.id
    teamByTri[t.tricode] = t
  }
  return { idByTri, teamByTri }
}

function recentForm(games, n = RECENT) {
  if (!games?.length) return null
  const slice = games.slice(-n)
  const wins = slice.filter((g) => g.won).length
  const avgDiff = slice.reduce((a, g) => a + (g.diff || 0), 0) / slice.length
  return { gp: slice.length, wins, losses: slice.length - wins, avgDiff }
}

const fmtPct = (v) => (v == null ? '—' : `${(v * 100).toFixed(1)}%`)
const fmtNum = (v, d = 1) => (v == null ? '—' : v.toFixed(d))

const LOWER_IS_BETTER = new Set(['def_rating', 'tov_pct'])
const NEUTRAL = new Set(['pace'])

function compareCell(teamVal, oppVal, key) {
  if (teamVal == null || oppVal == null) return 'mp-neutral'
  if (NEUTRAL.has(key)) return 'mp-neutral'
  if (teamVal === oppVal) return 'mp-neutral'
  const teamBetter = LOWER_IS_BETTER.has(key)
    ? teamVal < oppVal
    : teamVal > oppVal
  return teamBetter ? 'mp-hawks-better' : 'mp-opp-better'  // CSS classes kept for back-compat styling
}

const STAT_ROWS = [
  { key: 'pace',       label: 'Pace',    format: (v) => fmtNum(v, 1) },
  { key: 'off_rating', label: 'Off Rtg', format: (v) => fmtNum(v, 1) },
  { key: 'def_rating', label: 'Def Rtg', format: (v) => fmtNum(v, 1) },
  { key: 'net_rating', label: 'Net',     format: (v) => (v == null ? '—' : `${v > 0 ? '+' : ''}${v.toFixed(1)}`) },
  { key: 'efg_pct',    label: 'eFG%',    format: fmtPct },
  { key: 'tov_pct',    label: 'TOV%',    format: fmtPct },
  { key: 'oreb_pct',   label: 'OReb%',   format: fmtPct },
  { key: 'fta_rate',   label: 'FTr',     format: (v) => fmtNum(v, 3) },
]

export default function MatchupPreview({
  teamId = HAWKS_TEAM_ID,
  // Optional: specific-game mode (used by BoxScorePage on future-game branch).
  // When both awayTeamId + homeTeamId are provided, renders that exact matchup
  // instead of "<teamId's next game>". The "NEXT GAME" eyebrow + the date
  // byline + the card-as-link all turn off, since the user is already on
  // that game's page and the box score page already shows the date above.
  awayTeamId = null,
  homeTeamId = null,
}) {
  const specificGame = awayTeamId != null && homeTeamId != null
  const isHawks = !specificGame && teamId === HAWKS_TEAM_ID
  const teamTricode = TEAM_ID_TO_TRICODE[teamId] || 'ATL'

  const [sched, setSched]           = useState(null)   // Hawks schedule file (Hawks path only)
  const [leagueSched, setLeagueSched] = useState(null) // Per-team league schedule file (non-Hawks path)
  const [stats, setStats]           = useState(null)
  const [gamesByTeam, setGamesByTeam] = useState(null)
  const [error, setError]           = useState(null)

  useEffect(() => {
    let cancelled = false
    // In specific-game mode we only need team stats + per-team game logs
    // (for Last 5). Skip the schedule fetches entirely.
    const scheduleFetch = specificGame
      ? Promise.resolve(null)
      : isHawks
        ? fetch(`/schedule-${SEASON}.json`).then((r) => (r.ok ? r.json() : null))
        : Promise.resolve(null)
    const leagueSchedFetch = specificGame
      ? Promise.resolve(null)
      : isHawks
        ? Promise.resolve(null)
        : fetch(`/league_schedule-${SEASON}.json`).then((r) => (r.ok ? r.json() : null))

    Promise.all([
      scheduleFetch,
      leagueSchedFetch,
      fetch(`/league_team_stats-${SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
      fetch(`/league_team_games-${SEASON}.json`).then((r) => (r.ok ? r.json() : null)),
    ])
      .then(([s, ls, st, gt]) => {
        if (cancelled) return
        setSched(s)
        setLeagueSched(ls)
        setStats(st)
        setGamesByTeam(gt?.games_by_team || null)
      })
      .catch((e) => { if (!cancelled) setError(e.message) })
    return () => { cancelled = true }
  }, [isHawks, specificGame])

  // ========= Resolve the two teams this card will render =========
  // Specific-game mode: both ids passed by caller (BoxScorePage).
  // Next-game mode: look up teamId's schedule, find first non-Final game,
  //                 render teamId vs that game's opponent.
  const teamGames = useMemo(() => {
    if (specificGame) return null  // unused in specific-game mode
    if (isHawks) return sched?.games || null
    const entry = leagueSched?.schedules_by_team?.[String(teamId)]
    return entry?.games || null
  }, [specificGame, isHawks, sched, leagueSched, teamId])

  const nextGame = useMemo(() => {
    if (specificGame) return null
    if (!teamGames) return null
    return teamGames.find((g) => g.status_code !== 3) || null
  }, [specificGame, teamGames])

  if (error || !stats || !gamesByTeam) return null
  if (!specificGame && (!teamGames || !nextGame)) return null

  const { idByTri, teamByTri } = buildTricodeIndex(stats.teams)

  // In specific-game mode the caller passes both team ids directly.
  // Convert to tricodes via the shared TEAM_ID_TO_TRICODE map, then look
  // up each team's stats + id-resolved-by-tricode (for recent-form games).
  const leftTricode  = specificGame ? TEAM_ID_TO_TRICODE[awayTeamId] : teamTricode
  const rightTricode = specificGame ? TEAM_ID_TO_TRICODE[homeTeamId] : nextGame.opp_tricode
  const leftStats  = teamByTri[leftTricode]
  const rightStats = teamByTri[rightTricode]
  if (!leftStats || !rightStats) return null

  const leftIdResolved  = idByTri[leftTricode]
  const rightIdResolved = idByTri[rightTricode]
  const leftForm  = recentForm(gamesByTeam[String(leftIdResolved)])
  const rightForm = recentForm(gamesByTeam[String(rightIdResolved)])

  // ========= Header fields (differ between the two modes) =========
  let eyebrow = null
  let title
  let whenLabel = null
  if (specificGame) {
    // "Portland Trail Blazers at Washington Wizards" — away team first,
    // "at" linking to the home team. No eyebrow, no date (the BoxScorePage
    // header already carries the date + tipoff above this card).
    title = `${leftStats.name} at ${rightStats.name}`
  } else {
    // Existing TeamHomePage framing — unchanged.
    const [y, m, d] = nextGame.date.split('-').map(Number)
    const dateObj = new Date(y, m - 1, d)
    const dateLabel = dateObj.toLocaleDateString(undefined, {
      weekday: 'short', month: 'short', day: 'numeric',
    })
    const vsAt = nextGame.home_away === 'home' ? 'vs' : '@'
    const teamHeaderName = isHawks ? 'Hawks' : teamTricode
    eyebrow = 'Next Game'
    title = `${teamHeaderName} ${vsAt} ${nextGame.opp_name || nextGame.opp_tricode}`
    whenLabel = `${dateLabel} · ${nextGame.status || 'TBD'}`
  }

  // ========= Render (shared layout, wrapper differs by mode) =========
  // In next-game mode the whole card is a <Link to={game page}>. In
  // specific-game mode we're already on the game page, so render as a
  // plain <div>.
  const Wrapper = specificGame ? 'div' : Link
  const wrapperProps = specificGame
    ? { className: 'mp-section' }
    : { to: `/games/${nextGame.game_id}`, className: 'mp-section mp-link' }

  return (
    <Wrapper {...wrapperProps}>
      <header className="mp-head">
        <div className="mp-head-left">
          {eyebrow && <span className="mp-eyebrow">{eyebrow}</span>}
          <h2 className="mp-title">{title}</h2>
          {whenLabel && <span className="mp-when">{whenLabel}</span>}
        </div>
      </header>

      <div className="mp-h2h">
        <table className="mp-table">
          <thead>
            <tr>
              <th className="mp-col-team" style={{ textAlign: 'right' }}>{leftTricode}</th>
              <th className="mp-col-stat">Stat</th>
              <th className="mp-col-team" style={{ textAlign: 'left' }}>{rightTricode}</th>
            </tr>
          </thead>
          <tbody>
            {STAT_ROWS.map((row) => {
              const l = leftStats[row.key]
              const r = rightStats[row.key]
              const cls = compareCell(l, r, row.key)
              return (
                <tr key={row.key}>
                  <td className={`mp-val ${cls === 'mp-hawks-better' ? 'mp-better' : cls === 'mp-opp-better' ? 'mp-worse' : ''}`}
                      style={{ textAlign: 'right' }}>
                    {row.format(l)}
                  </td>
                  <td className="mp-label">{row.label}</td>
                  <td className={`mp-val ${cls === 'mp-opp-better' ? 'mp-better' : cls === 'mp-hawks-better' ? 'mp-worse' : ''}`}
                      style={{ textAlign: 'left' }}>
                    {row.format(r)}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      <div className="mp-form-row">
        <RecentFormBlock label={`${leftTricode} last 5`} form={leftForm} />
        <RecentFormBlock label={`${rightTricode} last 5`} form={rightForm} />
      </div>
    </Wrapper>
  )
}

function RecentFormBlock({ label, form }) {
  if (!form || !form.gp) {
    return (
      <div className="mp-form-block mp-form-empty">
        <span className="mp-form-label">{label}</span>
        <span className="mp-form-sub">no games yet</span>
      </div>
    )
  }
  const diffColor = form.avgDiff > 0 ? 'mp-better' : form.avgDiff < 0 ? 'mp-worse' : ''
  const diffSign = form.avgDiff > 0 ? '+' : ''
  return (
    <div className="mp-form-block">
      <span className="mp-form-label">{label}</span>
      <div className="mp-form-row-inner">
        <span className="mp-form-record">{form.wins}-{form.losses}</span>
        <span className={`mp-form-diff ${diffColor}`}>
          {diffSign}{form.avgDiff.toFixed(1)} avg diff
        </span>
      </div>
    </div>
  )
}
