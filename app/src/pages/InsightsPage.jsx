import { useEffect, useMemo, useState } from 'react'
import RegressionCandidates from '../components/RegressionCandidates'
import FormWatchRow from '../components/FormWatchRow'
import CalibrationDiagram from '../components/CalibrationDiagram'
import { useActiveTeam } from '../contexts/TeamContext'
import { TRICODE_TO_TEAM_ID, nicknameFor } from '../lib/teamIds'

/**
 * Insights — forward-looking, analytical stats that don't fit under
 * the player-centric Advanced tabs or the team-centric Standings.
 *
 * Current layout (see claude/advanced-metrics-plan.md for history):
 *
 *   Main grid (≥900px):
 *     Left column, full height:
 *       - Regression Candidates (table) — ranked Hawks + League tabs
 *     Right column, top-aligned:
 *       - Team pill row (30 teams; defaults to the global active team) +
 *         Form Watch — who's hot / cold vs season, for the picked team.
 *
 *   Below 900px: both stack full-width in source order (Regression → Form
 *   Watch).
 *
 * Dec 5, 2026 — league-wide pivot Phase 2 (Insights hybrid, S2 scope):
 *   Form Watch is now team-aware via a local pill-row filter above the
 *   Form Watch column. Pill defaults to the global active team but is
 *   independent of it (narrow Insights view without flipping every other
 *   tab). RegressionCandidates already had Hawks + League tabs built in,
 *   so it stays unchanged.
 *
 *   PaceProjections and MilestonesToWatch were dropped from this page in
 *   the same change. Their data source (/hawksData-<season>.json) has no
 *   league-wide equivalent on disk, so making them team-aware required
 *   new pipeline work not in this session's scope. The component files
 *   stay in the repo as a starting point for a future per-player profile
 *   adaptation — see follow-up #38.
 *
 * History:
 *   Nov 19: moved Form Watch here from the Player Stats tab.
 *   Nov 20: added Pace Projections as a third row.
 *   Nov 20: added Milestones to Watch as a fourth row.
 *   Nov 29 AM: removed the Regression Candidates scatter plot (top row).
 *           Matchup Preview moved into the right column of the main grid,
 *           directly above Form Watch.
 *   Nov 29 PM: Matchup Preview moved back to the home page; Insights
 *           right column is now Form Watch alone, top-aligned.
 *   Dec 5: Pace Projections + Milestones to Watch removed (see above);
 *           Form Watch made team-aware via local pill row.
 */

// Alphabetize the 30 real NBA teams for the pill row — matches TeamPicker's
// alphabetize-by-tricode convention so users scanning for LAL land in a
// predictable spot.
const TEAM_TRICODES = Object.keys(TRICODE_TO_TEAM_ID).sort()

export default function InsightsPage({ leagueLeaderboards, season }) {
  const { activeTricode } = useActiveTeam()
  const hasRegression = !!leagueLeaderboards

  // Local pill selection — defaults to the global active team but is
  // independent of it. Lets the user narrow Insights to a specific team
  // without flipping every other tab in the app.
  const [picked, setPicked] = useState(activeTricode)

  // Re-sync the local pill if the user later changes the global active
  // team (e.g. picks GSW from the top-nav TeamPicker). Without this, the
  // pill would stay stuck on whatever it was initialized to.
  useEffect(() => {
    setPicked(activeTricode)
  }, [activeTricode])

  // Self-fetch the per-team game logs that Form Watch consumes. Mirrors
  // the pattern TrendsPage uses — InsightsPage owns its own data path
  // rather than relying on App.jsx's (Hawks-only) gameLogs prop.
  const [gameLogs, setGameLogs] = useState(null)
  const [loaded, setLoaded] = useState(false)

  // Team-filtered players for RegressionCandidates' first tab. Pulled from
  // leagueLeaderboards (which has every team's players with the .zones
  // shape the widget needs) instead of the Hawks-only playerData prop we
  // used before — otherwise the first tab was stuck on Hawks no matter
  // which team the pill selected.
  const pickedPlayers = useMemo(() => {
    if (!leagueLeaderboards?.players) return []
    return leagueLeaderboards.players.filter((p) => p.team === picked)
  }, [leagueLeaderboards, picked])
  useEffect(() => {
    if (!season || !picked) return
    const tid = TRICODE_TO_TEAM_ID[picked]
    if (!tid) return
    setLoaded(false)
    fetch(`/team_game_logs/${tid}-${season}.json`)
      .then((r) => (r.ok ? r.json() : null))
      .catch(() => null)
      .then((gl) => {
        setGameLogs(gl)
        setLoaded(true)
      })
  }, [season, picked])

  return (
    <div className="insights-page">
      <div className="insights-main-grid">
        <div className="insights-regression-col">
          {hasRegression && (
            <RegressionCandidates
              teamPlayers={pickedPlayers}
              teamTricode={picked}
              leaguePlayers={leagueLeaderboards.players}
              view="table"
            />
          )}
        </div>
        <div className="insights-formwatch-col">
          <div className="insights-pill-row" role="tablist" aria-label="Filter Form Watch by team">
            {TEAM_TRICODES.map((tc) => (
              <button
                key={tc}
                type="button"
                role="tab"
                aria-selected={tc === picked}
                className={`insights-pill${tc === picked ? ' active' : ''}`}
                onClick={() => setPicked(tc)}
                title={nicknameFor(tc)}
              >
                {tc}
              </button>
            ))}
          </div>
          {!loaded ? (
            <p className="form-watch-empty">Loading…</p>
          ) : (
            <FormWatchRow gameLogs={gameLogs} />
          )}
        </div>
      </div>

      {/* Dec 15 PM — #21 Calibration (reliability diagram). Reads
          /scored_predictions-<season>.jsonl written by #22 Phase 4.
          Kevin flagged the alternative placement: this could move to a
          Player Projections sub-tab if that fits the forecasting story
          better than being here at the bottom of Insights. Revisit
          once we see how often it's actually read. */}
      <div className="insights-calibration-row">
        <CalibrationDiagram season={season} />
      </div>
    </div>
  )
}
