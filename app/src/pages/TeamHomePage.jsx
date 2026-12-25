import { useParams } from 'react-router-dom'
import BackLink from '../components/BackLink'
import TeamLogo from '../components/TeamLogo'
import HeaderStats from '../components/HeaderStats'
import TeamStats from '../components/TeamStats'
import PointDifferentialChart from '../components/PointDifferentialChart'
import RollingPowerRating from '../components/RollingPowerRating'
import TeamPicker from '../components/TeamPicker'
import MatchupPreview from '../components/MatchupPreview'
import TeamClutchCard from '../components/TeamClutchCard'

/**
 * TeamHomePage — identical layout to the Hawks `/` home page, but for any
 * team. Reachable at `/teams/:tricode` (e.g. /teams/BOS) from the Standings
 * tab. The ATL page here mirrors `/`, so this route works for the Hawks too.
 *
 * URL slug is the 3-letter tricode (ATL, BOS, LAL, …). We resolve it by
 * walking standingsData (which has `abbr` + `team_id`), then look the team
 * up in TeamStatsData by id.
 *
 * Nov 19, 2026: Rolling Power Rating (ELO) is now shown on every team page
 * next to a real cumulative point-differential chart for that team — same
 * top-row layout as the Hawks home page. The point-diff chart now reads
 * league_team_games-{season}.json (every team) rather than the
 * schedule-{season}.json file (Hawks-only).
 *
 * NOTE: the top-level tabs (Player Stats, Standings, Leaders, Advanced)
 * remain Hawks-focused everywhere by design. If we later want them to
 * reflect the selected team (e.g. BOS's player stats on /teams/BOS), that's
 * a much bigger lift — see the followup doc.
 */
export default function TeamHomePage({ teamData, standingsData, season, isCurrentSeason = true }) {
  const { tricode } = useParams()
  const upper = (tricode || '').toUpperCase()

  if (!teamData || !standingsData) {
    return <p className="empty-state">Loading…</p>
  }

  // Resolve tricode → team_id via standings, then stats via TeamStatsData.
  const allStandings = [...(standingsData.east || []), ...(standingsData.west || [])]
  const standingsRow = allStandings.find((t) => t.abbr === upper)
  if (!standingsRow) {
    return (
      <div className="empty-state">
        <p>Unknown team: <code>{tricode}</code>.</p>
        <p><BackLink /></p>
      </div>
    )
  }

  const team = teamData.teams.find((t) => t.id === standingsRow.team_id)
  if (!team) {
    return (
      <div className="empty-state">
        <p>Stats not available yet for {standingsRow.name}.</p>
        <p><BackLink /></p>
      </div>
    )
  }

  return (
    <>
      <div className="team-home-header">
        <BackLink className="team-home-back" />
        <h2 className="team-home-name"><TeamLogo teamId={standingsRow.team_id} size={32} />{standingsRow.name}</h2>
        {/* Dec 23, 2026: on-page team switcher — Q2=A reuse <TeamPicker>. */}
        <div className="page-team-switcher"><TeamPicker /></div>
      </div>

      {/* Row 1: ELO + Matchup Preview — mirrors the Hawks HomePage layout. */}
      <div
        className="home-grid"
        style={{
          display: 'grid',
          gridTemplateColumns: isCurrentSeason ? 'minmax(0, 1.8fr) minmax(0, 1.2fr) minmax(0, 1fr)' : 'minmax(0, 1.8fr) minmax(0, 1fr)',
          gap: '1.5rem',
          padding: '1rem 0',
          maxWidth: '100%',
          overflowX: 'hidden',
        }}
      >
        <section className="home-elo" style={{ minWidth: 0, maxWidth: '100%', overflowX: 'hidden' }}>
          <RollingPowerRating teamId={team.id} teamName={standingsRow.name} season={season} />
        </section>
        {isCurrentSeason && (
          <section className="home-matchup" style={{ minWidth: 0, maxWidth: '100%', overflowX: 'hidden' }}>
            <MatchupPreview teamId={team.id} />
          </section>
        )}
        <section className="home-clutch" style={{ minWidth: 0, maxWidth: '100%', overflowX: 'hidden' }}>
          <TeamClutchCard teamId={team.id} teamName={standingsRow.name} season={season} tricode={upper} standings={standingsData} />
        </section>
      </div>

      {/* Row 2: KPI tiles (2×4) + Cumulative point differential. */}
      <div className="home-kpi-chart-row">
        <section className="home-kpi" style={{ minWidth: 0, maxWidth: '100%', overflowX: 'hidden' }}>
          <HeaderStats team={team} twoColumn />
        </section>
        <section className="home-point-diff" style={{ minWidth: 0, maxWidth: '100%', overflowX: 'hidden' }}>
          <PointDifferentialChart season={season} teamId={team.id} />
        </section>
      </div>

      <section className="home-team-stats-full">
        <TeamStats team={team} allTeams={teamData.teams} />
      </section>
    </>
  )
}
