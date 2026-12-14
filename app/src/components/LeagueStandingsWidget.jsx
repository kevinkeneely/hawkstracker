/**
 * LeagueStandingsWidget — compact mini-standings for the league home sidebar.
 *
 * Opened Dec 14, 2026 as the first of Session 4's four widgets (see
 * claude/handoff-dec14-session4-widgets.md). East stacked above West, both
 * conferences always visible. Columns: rank, logo, tricode, W-L, GB.
 * Row click → /:tricode (the team's home page).
 *
 * Narrower than the main /standings page by design — 260px sidebar can't
 * fit PCT / L10 / Streak / home-road records. Those stay on the full page.
 *
 * Active-team highlight: when a team is in localStorage (picker breadcrumb),
 * its row gets the shared `active-team-row` style — mirrors the main page.
 */
import { Link } from 'react-router-dom'
import { useActiveTeam } from '../contexts/TeamContext'
import TeamLogo from './TeamLogo'

export default function LeagueStandingsWidget({ standingsData }) {
  const { activeTeamId } = useActiveTeam()
  if (!standingsData) return null

  return (
    <div className="league-standings-widget">
      <h3 className="league-standings-widget-title">Standings</h3>
      <ConferenceMini name="East" teams={standingsData.east} activeTeamId={activeTeamId} />
      <ConferenceMini name="West" teams={standingsData.west} activeTeamId={activeTeamId} />
    </div>
  )
}

function ConferenceMini({ name, teams, activeTeamId }) {
  return (
    <div className="league-standings-conf">
      <h4 className="league-standings-conf-name">{name}</h4>
      <table className="league-standings-table">
        <thead>
          <tr className="lsw-head-row">
            <th className="lsw-rank">#</th>
            <th className="lsw-team">Team</th>
            <th className="lsw-wl">W-L</th>
            <th className="lsw-gb">GB</th>
          </tr>
        </thead>
        <tbody>
          {teams.map((t) => (
            <tr
              key={t.team_id}
              className={t.team_id === activeTeamId ? 'active-team-row' : ''}
            >
              <td className="lsw-rank">{t.conf_rank}</td>
              <td className="lsw-team">
                <Link
                  to={`/${t.abbr}`}
                  className={
                    t.team_id === activeTeamId
                      ? 'active-team-row-link team-row-link'
                      : 'team-row-link'
                  }
                >
                  <TeamLogo teamId={t.team_id} size={16} className="lsw-logo" />
                  <span className="lsw-tricode">{t.abbr}</span>
                </Link>
              </td>
              <td className="lsw-wl">{t.w}-{t.l}</td>
              <td className="lsw-gb">{formatGb(t.gb)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// Show "—" for 0 games back; otherwise the number. Matches StandingsPage.
function formatGb(gb) {
  if (gb == null || gb === 0) return '—'
  return gb.toString()
}
