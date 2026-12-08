import { Link } from 'react-router-dom'
import ScheduleStrip from '../components/ScheduleStrip'
import { useActiveTeam } from '../contexts/TeamContext'
import TeamLogo from '../components/TeamLogo'

// Phase 2 of the league-wide pivot (Dec 3, 2026): row highlighting now
// follows the active team from TeamContext rather than being hardcoded
// to Hawks. CSS class renamed hawks-row -> active-team-row to match the
// new semantics (Hawks was a special case of the active-team pattern).

export default function StandingsPage({ standingsData, season }) {
  const { activeTeamId } = useActiveTeam()
  if (!standingsData) return null

  return (
    <div className="standings">
      <ScheduleStrip season={season} />
      <ConferenceTable name="Eastern Conference" teams={standingsData.east} activeTeamId={activeTeamId} />
      <ConferenceTable name="Western Conference" teams={standingsData.west} activeTeamId={activeTeamId} />
    </div>
  )
}

function ConferenceTable({ name, teams, activeTeamId }) {
  return (
    <div className="conference">
      <h2 className="conference-name">{name}</h2>
      <table className="standings-table">
        <thead>
          <tr>
            <th>#</th>
            <th>Team</th>
            <th>W-L</th>
            <th>PCT</th>
            <th>GB</th>
            <th>L10</th>
            <th>Streak</th>
          </tr>
        </thead>
        <tbody>
          {teams.map((t) => (
            <tr
              key={t.team_id}
              className={t.team_id === activeTeamId ? 'active-team-row' : ''}
            >
              <td>{t.conf_rank}</td>
              <td>
                <Link
                  to={`/teams/${t.abbr}`}
                  className={t.team_id === activeTeamId ? 'active-team-row-link team-row-link' : 'team-row-link'}
                >
                  <TeamLogo teamId={t.team_id} size={20} className="team-row-logo" />
                  <span className="team-name-full">{t.name}</span>
                  <span className="team-name-abbr">{t.abbr}</span>
                </Link>
              </td>
              <td>{t.w}-{t.l}</td>
              <td>{formatPct(t.pct)}</td>
              <td>{formatGb(t.gb)}</td>
              <td>{t.last_10}</td>
              <td>{t.streak}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// ".500" style — no leading zero.
function formatPct(pct) {
  if (pct == null) return '—'
  return pct.toFixed(3).replace(/^0/, '')
}

// Show "—" for 0 games back; otherwise show the number.
function formatGb(gb) {
  if (gb == null || gb === 0) return '—'
  return gb.toString()
}