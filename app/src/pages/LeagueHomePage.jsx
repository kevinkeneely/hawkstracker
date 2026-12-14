/**
 * LeagueHomePage — the new `/` for the site, replacing the Hawks-default
 * HomeRedirect that bounced users to /teams/ATL.
 *
 * Opened Dec 14, 2026 as part of Session 3 step 5+6+7 of the
 * league-home-dashboard project. This commit ships an EMPTY SKELETON only:
 * a left sidebar + a two-column top row + a full-width bottom row, each
 * cell holding a "Coming soon" placeholder with the widget name.
 *
 * Session 4 fills the four cells with real widgets (see
 * claude/league-home-dashboard-plan.md "The four widgets"):
 *   - Sidebar       → Standings (East/West compact)
 *   - Top-left      → Team Efficiency Map (Off Rtg vs Def Rtg scatter)
 *   - Top-right     → Team Power Ratings (ELO line chart over the season)
 *   - Bottom        → Tonight's Games (upcoming-week card strip)
 *
 * No team context required — this page renders the same for every visitor.
 * The sidebar lives only here (not on team pages); the top-tabs chrome
 * from App.jsx stays consistent across both.
 */

import LeagueStandingsWidget from '../components/LeagueStandingsWidget'
import TeamEfficiencyMap from '../components/TeamEfficiencyMap'
import TeamPowerRatingsChart from '../components/TeamPowerRatingsChart'

export default function LeagueHomePage({ standingsData, teamData, season }) {
  return (
    <div className="league-home">
      <aside className="league-sidebar">
        <LeagueStandingsWidget standingsData={standingsData} />
      </aside>
      <div className="league-main">
        <div className="league-top-row">
          <TeamEfficiencyMap teamData={teamData} />
          <TeamPowerRatingsChart season={season} />
        </div>
        <div className="league-bottom-row">
          <WidgetPlaceholder title="Tonight's Games" note="Upcoming-week cards — Session 4" />
        </div>
      </div>
    </div>
  )
}

function WidgetPlaceholder({ title, note }) {
  return (
    <div className="league-widget-placeholder">
      <h3 className="league-widget-placeholder-title">{title}</h3>
      <p className="league-widget-placeholder-note">{note}</p>
    </div>
  )
}
