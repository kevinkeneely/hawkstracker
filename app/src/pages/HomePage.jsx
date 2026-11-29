import HeaderStats from '../components/HeaderStats'
import TeamStats from '../components/TeamStats'
import PointDifferentialChart from '../components/PointDifferentialChart'
import RollingPowerRating from '../components/RollingPowerRating'
import MatchupPreview from '../components/MatchupPreview'

// HomePage — default landing page at `/`.
//
// Layout (top to bottom):
//   1. Top row (50/50 on ≥420px wide, stacks below): ELO Power Rating +
//      Matchup Preview. Rolling Power Rating gives the season-long "how
//      good is this team" read; Matchup Preview gives the right-now
//      "what's next" read.
//   2. Second row (50/50 on ≥900px, stacks below): KPI tile strip (laid
//      out 2 cols × 4 rows so its height sits next to the chart cleanly)
//      + Cumulative point differential chart.
//   3. Team Stats, full width.
//
// History:
//   Nov 17, 2026: ELO moved here from the Insights tab so the home page
//     is the single "how is the team doing" snapshot.
//   Nov 29, 2026: Matchup Preview moved back here from the Insights tab
//     and paired with ELO in row 1. Point differential chart moved down
//     to row 2 next to the KPI tiles (now stacked 2×4 instead of 4×2) so
//     the heights line up. Insights tab now holds only Regression
//     Candidates + Form Watch.
export default function HomePage({ hawks, teamData, season }) {
  // Early-season / empty-data fallback: before the Hawks have played a game,
  // the stats endpoints return no rows. Mirror TeamStatsPage's empty state so
  // the home page doesn't look broken on the first visit of the season.
  if (!hawks) {
    return (
      <p className="empty-state">
        The dashboard will populate once the Hawks have played their first game.
      </p>
    )
  }

  return (
    <>
      {/* Row 1: ELO + Matchup Preview */}
      <div
        className="home-grid"
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 420px), 1fr))',
          gap: '1.5rem',
          padding: '1rem 0',
          maxWidth: '100%',
          overflowX: 'hidden',
        }}
      >
        <section className="home-elo" style={{ minWidth: 0, maxWidth: '100%', overflowX: 'hidden' }}>
          <RollingPowerRating />
        </section>
        <section className="home-matchup" style={{ minWidth: 0, maxWidth: '100%', overflowX: 'hidden' }}>
          <MatchupPreview />
        </section>
      </div>

      {/* Row 2: KPI tiles (2×4) + Cumulative point differential */}
      <div className="home-kpi-chart-row">
        <section className="home-kpi" style={{ minWidth: 0, maxWidth: '100%', overflowX: 'hidden' }}>
          <HeaderStats team={hawks} twoColumn />
        </section>
        <section className="home-point-diff" style={{ minWidth: 0, maxWidth: '100%', overflowX: 'hidden' }}>
          <PointDifferentialChart season={season} />
        </section>
      </div>

      <section className="home-team-stats-full">
        <TeamStats team={hawks} allTeams={teamData.teams} />
      </section>
    </>
  )
}
