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

export default function MatchupPreview({ teamId = HAWKS_TEAM_ID }) {
  const isHawks = teamId === HAWKS_TEAM_ID
  const teamTricode = TEAM_ID_TO_TRICODE[teamId] || 'ATL'

  const [sched, setSched]           = useState(null)   // Hawks schedule file (Hawks path only)
  const [leagueSched, setLeagueSched] = useState(null) // Per-team league schedule file (non-Hawks path)
  const [stats, setStats]           = useState(null)
  const [gamesByTeam, setGamesByTeam] = useState(null)
  const [error, setError]           = useState(null)

  useEffect(() => {
    let cancelled = false
    const scheduleFetch = isHawks
      ? fetch(`/schedule-${SEASON}.json`).then((r) => (r.ok ? r.json() : null))
      : Promise.resolve(null)
    const leagueSchedFetch = isHawks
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
  }, [isHawks])

  // Pull this team's game list from the right source.
  const teamGames = useMemo(() => {
    if (isHawks) return sched?.games || null
    const entry = leagueSched?.schedules_by_team?.[String(teamId)]
    return entry?.games || null
  }, [isHawks, sched, leagueSched, teamId])

  const nextGame = useMemo(() => {
    if (!teamGames) return null
    // status_code: 1 = upcoming, 2 = live, 3 = Final. First non-Final is next.
    return teamGames.find((g) => g.status_code !== 3) || null
  }, [teamGames])

  if (error || !stats || !gamesByTeam) return null
  if (!teamGames) return null
  if (!nextGame) return null

  const { idByTri, teamByTri } = buildTricodeIndex(stats.teams)
  const teamStats = teamByTri[teamTricode]
  const oppStats  = teamByTri[nextGame.opp_tricode]
  if (!teamStats || !oppStats) return null

  const teamIdResolved = idByTri[teamTricode]
  const oppId          = idByTri[nextGame.opp_tricode]
  const teamForm = recentForm(gamesByTeam[String(teamIdResolved)])
  const oppForm  = recentForm(gamesByTeam[String(oppId)])

  // Pretty-print the game date. The ISO date is in ET (NBA's local). Parse
  // manually to avoid timezone drift on the client.
  const [y, m, d] = nextGame.date.split('-').map(Number)
  const dateObj = new Date(y, m - 1, d)
  const dateLabel = dateObj.toLocaleDateString(undefined, {
    weekday: 'short', month: 'short', day: 'numeric',
  })
  const vsAt = nextGame.home_away === 'home' ? 'vs' : '@'

  // Team-name header: Hawks keeps "Hawks" for the branded feel; other teams
  // use their tricode since we don't necessarily have a short name handy.
  const teamHeaderName = isHawks ? 'Hawks' : teamTricode

  return (
    <Link to={`/games/${nextGame.game_id}`} className="mp-section mp-link">
      <header className="mp-head">
        <div className="mp-head-left">
          <span className="mp-eyebrow">Next Game</span>
          <h2 className="mp-title">
            {teamHeaderName} {vsAt} {nextGame.opp_name || nextGame.opp_tricode}
          </h2>
          <span className="mp-when">{dateLabel} · {nextGame.status || 'TBD'}</span>
        </div>
      </header>

      {/* Head-to-head stats */}
      <div className="mp-h2h">
        <table className="mp-table">
          <thead>
            <tr>
              <th className="mp-col-team" style={{ textAlign: 'right' }}>{teamTricode}</th>
              <th className="mp-col-stat">Stat</th>
              <th className="mp-col-team" style={{ textAlign: 'left' }}>{nextGame.opp_tricode}</th>
            </tr>
          </thead>
          <tbody>
            {STAT_ROWS.map((row) => {
              const h = teamStats[row.key]
              const o = oppStats[row.key]
              const cls = compareCell(h, o, row.key)
              return (
                <tr key={row.key}>
                  <td className={`mp-val ${cls === 'mp-hawks-better' ? 'mp-better' : cls === 'mp-opp-better' ? 'mp-worse' : ''}`}
                      style={{ textAlign: 'right' }}>
                    {row.format(h)}
                  </td>
                  <td className="mp-label">{row.label}</td>
                  <td className={`mp-val ${cls === 'mp-opp-better' ? 'mp-better' : cls === 'mp-hawks-better' ? 'mp-worse' : ''}`}
                      style={{ textAlign: 'left' }}>
                    {row.format(o)}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      {/* Recent form — last 5 games each */}
      <div className="mp-form-row">
        <RecentFormBlock label={`${teamTricode} last 5`} form={teamForm} />
        <RecentFormBlock label={`${nextGame.opp_tricode} last 5`} form={oppForm} />
      </div>
    </Link>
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
