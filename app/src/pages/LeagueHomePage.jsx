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
import LeagueLeadersStrip from '../components/LeagueLeadersStrip'
import TeamEfficiencyMap from '../components/TeamEfficiencyMap'
import TeamPowerRatingsChart from '../components/TeamPowerRatingsChart'
import TonightsGames from '../components/TonightsGames'

export default function LeagueHomePage({ standingsData, teamData, season, currentSeason, leaderboards }) {
  // Tonight's Games is live-schedule data — only meaningful on the current
  // season. On historical seasons we hide the whole bottom row rather than
  // show a "No games this week" empty state that reads as broken.
  const isCurrentSeason = !currentSeason || season === currentSeason
  return (
    <div className="league-home">
      {/* Dec 27 (take 3): Tonight's Games is now a direct child of
          .league-home — hoisted out of .league-main so it can span
          BOTH grid columns at the top of the page (full-width),
          with Standings and the main two-up row flowing beneath it.
          Grid area naming handles placement in the CSS. */}
      {isCurrentSeason && (
        <div className="league-bottom-row">
          <TonightsGames season={season} />
        </div>
      )}
      <aside className="league-sidebar">
        <LeagueStandingsWidget standingsData={standingsData} season={season} />
      </aside>
      <div className="league-main">
        <div className="league-top-row">
          <TeamEfficiencyMap teamData={teamData} />
          <TeamPowerRatingsChart season={season} />
        </div>
      </div>
      {/* Dec 27: full-width leaders strip below the two-up row. Grid
          area 'leaders' is defined in CSS (grid-column: 1/-1). */}
      {leaderboards && (
        <div className="league-leaders-row">
          <LeagueLeadersStrip leaderboards={leaderboards} />
        </div>
      )}
    </div>
  )
}
