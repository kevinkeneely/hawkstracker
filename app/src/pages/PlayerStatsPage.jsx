import PlayerStatsTable from '../components/PlayerStatsTable'
import Tabs from '../components/Tabs'
import RapmTab from '../components/RapmTab'

// Nov 19: FormWatchRow moved to the Insights tab where it now sits
// side-by-side with the Regression Candidates table (50/50 on desktop,
// stacked on mobile).
//
// Nov 28 (Session N+1): This page is now tabbed. The default "Stats"
// tab is the existing PlayerStatsTable (Traditional / Advanced / Hustle
// toggles live inside that component). The "RAPM" tab shows Engelmann-
// derived 1-year and 3-year RAPM for the Hawks roster, with Off/Def
// breakdowns revealed on row click.
export default function PlayerStatsPage({ playerData }) {
  return (
    <Tabs
      tabs={[
        {
          key: 'stats',
          label: 'Stats',
          content: <PlayerStatsTable players={playerData.players} />,
        },
        {
          key: 'rapm',
          label: 'RAPM',
          content: <RapmTab players={playerData.players} />,
        },
      ]}
    />
  )
}
