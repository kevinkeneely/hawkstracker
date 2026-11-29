import MatchupPreview from '../components/MatchupPreview'
import RegressionCandidates from '../components/RegressionCandidates'
import FormWatchRow from '../components/FormWatchRow'
import PaceProjections from '../components/PaceProjections'
import MilestonesToWatch from '../components/MilestonesToWatch'

/**
 * Insights — forward-looking, analytical stats that don't fit under
 * the player-centric Advanced tabs or the team-centric Standings.
 *
 * Current layout (see claude/advanced-metrics-plan.md for history):
 *
 *   Main grid (≥900px):
 *     Left column, full height:
 *       - Regression Candidates (table) — ranked Hawks + League tabs
 *     Right column, stacked:
 *       - Matchup Preview  — next game head-to-head (top)
 *       - Form Watch       — who's hot / cold vs season (bottom)
 *
 *     Below 900px (tablets, phones): all three stack full-width in source
 *     order (Regression → Matchup → Form Watch).
 *
 *   Below the grid (full width):
 *     - Pace Projections — "on pace for X" cards per counting stat.
 *     - Milestones to Watch — career round numbers and personal bests on
 *       pace to be reached this season.
 *
 * History:
 *   Nov 19: moved Form Watch here from the Player Stats tab.
 *   Nov 20: added Pace Projections as a third row.
 *   Nov 20: added Milestones to Watch as a fourth row.
 *   Nov 29: removed the Regression Candidates scatter plot (top row).
 *           Matchup Preview moved into the right column of the main grid,
 *           directly above Form Watch. Regression table now spans the
 *           full height of the left column. One grid instead of two rows.
 *
 * Note: ELO (Rolling Power Rating) lives on the home page next to
 * the point-differential chart, since both answer "how is the team
 * doing right now" at a glance.
 */
export default function InsightsPage({ playerData, leagueLeaderboards, gameLogs }) {
  const hasRegression = playerData && leagueLeaderboards

  return (
    <div className="insights-page">
      <div className="insights-main-grid">
        <div className="insights-regression-col">
          {hasRegression && (
            <RegressionCandidates
              hawksPlayers={playerData.players}
              leaguePlayers={leagueLeaderboards.players}
              view="table"
            />
          )}
        </div>
        <div className="insights-matchup-col">
          <MatchupPreview />
        </div>
        <div className="insights-formwatch-col">
          <FormWatchRow gameLogs={gameLogs} />
        </div>
      </div>
      <PaceProjections />
      <MilestonesToWatch />
    </div>
  )
}
