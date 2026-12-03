import { useEffect, useState } from 'react'
import PlayerStatsTable from '../components/PlayerStatsTable'
import Tabs from '../components/Tabs'
import RapmTab from '../components/RapmTab'
import { useActiveTeam } from '../contexts/TeamContext'
import { HAWKS_TEAM_ID } from '../lib/teamIds'

// Phase 2 of the league-wide pivot (Dec 3, 2026). See
// claude/league-wide-pivot-plan.md.
//
// Hawks path (unchanged behavior): uses the existing playerData prop
// (which is the full enriched hawksData.json with career blocks, RAPM
// history, etc. — the richest dataset we have for the 14 Hawks players).
//
// Non-Hawks path (new, canary for Phase 2): fetches league_leaderboards
// and filters to the active team's tricode. The leaderboards file already
// carries ppg/rpg/apg + per/ffos/pis/twi_plus + hustle + defense per
// player (437 players league-wide) so it covers the Traditional stat
// view for any team. Advanced + RAPM tabs are hidden for non-Hawks this
// session — Phase 2 later sessions will wire them up as the per-team
// data layer matures.
export default function PlayerStatsPage({ playerData }) {
  const { activeTricode, activeTeamId } = useActiveTeam()
  const isHawks = activeTeamId === HAWKS_TEAM_ID

  // Hawks path: route exactly as before. No additional data fetch.
  if (isHawks) {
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

  // Non-Hawks path: Phase 2 canary. Fetch league leaderboards, filter to
  // the active team, render a minimal Traditional-stats table.
  return <NonHawksPlayerStats tricode={activeTricode} season={playerData?.season} />
}

function NonHawksPlayerStats({ tricode, season }) {
  const [players, setPlayers] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    let cancelled = false
    setPlayers(null)
    setError(null)
    const seasonParam = season || '2026-27'
    fetch(`/league_leaderboards-${seasonParam}.json`)
      .then((r) => r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`)))
      .then((data) => {
        if (cancelled) return
        const roster = (data.players || []).filter((p) => p.team === tricode)
        // Sort by minutes played, descending (same convention as Hawks table).
        roster.sort((a, b) => (b.mpg || 0) - (a.mpg || 0))
        setPlayers(roster)
      })
      .catch((e) => !cancelled && setError(e.message))
    return () => { cancelled = true }
  }, [tricode, season])

  if (error) return <p className="muted">Could not load player stats for {tricode}: {error}</p>
  if (players === null) return <p className="muted">Loading {tricode} roster…</p>
  if (players.length === 0) return <p className="muted">No qualifying players for {tricode} yet.</p>

  return (
    <div className="non-hawks-player-stats">
      <div className="phase2-canary-banner">
        Phase 2 preview — showing {tricode}. Advanced + RAPM tabs come online
        as team-specific data wires up in later Phase 2 sessions. Switch back
        to <strong>ATL</strong> via the team picker to see the full Hawks view.
      </div>
      <table className="basic-player-table">
        <thead>
          <tr>
            <th>Player</th>
            <th className="num">GP</th>
            <th className="num">MPG</th>
            <th className="num">PPG</th>
            <th className="num">RPG</th>
            <th className="num">APG</th>
            <th className="num">FG%</th>
            <th className="num">3P%</th>
            <th className="num">TS%</th>
            <th className="num">PER</th>
          </tr>
        </thead>
        <tbody>
          {players.map((p) => (
            <tr key={p.id}>
              <td>{p.name}</td>
              <td className="num">{p.gp}</td>
              <td className="num">{p.mpg?.toFixed(1)}</td>
              <td className="num">{p.ppg?.toFixed(1)}</td>
              <td className="num">{p.defense?.rpg?.toFixed(1) ?? '—'}</td>
              <td className="num">{p.apg?.toFixed(1)}</td>
              <td className="num">{((p.overall?.fg_pct ?? 0) * 100).toFixed(1)}</td>
              <td className="num">{((p.fg3_pct ?? 0) * 100).toFixed(1)}</td>
              <td className="num">{((p.ts_pct ?? 0) * 100).toFixed(1)}</td>
              <td className="num">{p.per?.toFixed(1) ?? '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
