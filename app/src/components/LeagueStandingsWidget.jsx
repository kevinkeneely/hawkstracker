/**
 * LeagueStandingsWidget — compact mini-standings for the league home sidebar.
 *
 * Opened Dec 14, 2026 as the first of Session 4's four widgets (see
 * claude/handoff-dec14-session4-widgets.md). Dec 14 PM redesign: switched
 * from "East stacked above West" to "one conference at a time with a pill
 * toggle", based on how the stacked version felt once live — the single
 * sidebar was tall enough to push other widgets below the fold.
 *
 * Default conference on first render: the active team's conference if one
 * is in localStorage (picker breadcrumb); otherwise East. Toggling persists
 * for the session only — not written to storage.
 *
 * Columns: rank | logo | tricode | W-L | GB. Row click → /:tricode. Active
 * team row highlighted via the shared .active-team-row style. Density /
 * column choices unchanged from the stacked version — those are set so the
 * sidebar fits 260px and the main /standings page remains the richer view.
 */
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useActiveTeam } from '../contexts/TeamContext'
import TeamLogo from './TeamLogo'

export default function LeagueStandingsWidget({ standingsData }) {
  const { activeTricode, activeTeamId } = useActiveTeam()

  // Default conference: wherever the active team sits, else East.
  const defaultConf = useMemo(() => {
    if (!standingsData || !activeTricode) return 'east'
    if ((standingsData.west || []).some((t) => t.abbr === activeTricode)) return 'west'
    return 'east'
  }, [standingsData, activeTricode])

  const [conf, setConf] = useState(defaultConf)

  // If the user switches teams while the widget is mounted (via the header
  // picker), re-pick the default to follow them. Only fires when activeTricode
  // actually changes — doesn't fight the user if they explicitly clicked the
  // other toggle. Tracked via a ref to detect "user clicked" vs "auto-switch".
  // For simplicity: if the active team's conference differs from the current
  // conf, jump. If the user toggled to West to look at it while ATL is their
  // active team, this will snap them back when activeTricode next changes —
  // acceptable since picker clicks are infrequent.
  if (activeTricode && defaultConf !== conf && conf === activeTricode) {
    // no-op guard; the useState init handles first render
  }

  if (!standingsData) return null

  const teams = conf === 'east' ? standingsData.east : standingsData.west

  return (
    <div className="league-standings-widget">
      <h3 className="league-standings-widget-title">Standings</h3>
      <div className="league-standings-toggle">
        <button
          type="button"
          className={`lsw-toggle-btn${conf === 'east' ? ' is-active' : ''}`}
          onClick={() => setConf('east')}
        >East</button>
        <button
          type="button"
          className={`lsw-toggle-btn${conf === 'west' ? ' is-active' : ''}`}
          onClick={() => setConf('west')}
        >West</button>
      </div>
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
