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
// (full enriched hawksData.json with career blocks, RAPM history, etc.).
//
// Non-Hawks path (Phase 2 canary, expanded Session 2): tabbed view with
//   Stats — basic Traditional table from league_leaderboards
//   RAPM  — fetched from engelmann_rapm-{1yr,3yr}-<season>.json, filtered
//           to the active team's roster, passed to the existing RapmTab
//           component in its expected shape.
// Advanced-tab-for-non-Hawks (PER / FFOS / PIS / TWI+) is deferred to a
// later Phase 2 session — it's in league_leaderboards already, but the
// PlayerStatsTable component expects enriched Hawks shape and needs a
// larger refactor to accept league shape too.
export default function PlayerStatsPage({ playerData }) {
  const { activeTricode, activeTeamId } = useActiveTeam()
  const isHawks = activeTeamId === HAWKS_TEAM_ID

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

  const season = playerData?.season || '2026-27'
  return (
    <Tabs
      tabs={[
        {
          key: 'stats',
          label: 'Stats',
          content: <NonHawksStatsView tricode={activeTricode} season={season} />,
        },
        {
          key: 'rapm',
          label: 'RAPM',
          content: <NonHawksRapmView tricode={activeTricode} teamId={activeTeamId} season={season} />,
        },
      ]}
    />
  )
}

/* -------- Non-Hawks Stats tab (Phase 2 Session 1 canary) ----------- */

function NonHawksStatsView({ tricode, season }) {
  const [players, setPlayers] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    let cancelled = false
    setPlayers(null); setError(null)
    fetch(`/league_leaderboards-${season}.json`)
      .then((r) => r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`)))
      .then((data) => {
        if (cancelled) return
        const roster = (data.players || []).filter((p) => p.team === tricode)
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
        Phase 2 preview — showing {tricode}. The Advanced tab (custom metrics
        PER / FFOS / PIS / TWI+ in tabular form) comes online in a later Phase 2
        session. Switch back to <strong>ATL</strong> via the team picker for
        the full Hawks view.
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

/* -------- Non-Hawks RAPM tab (Phase 2 Session 2) ------------------- */

/** Translate engelmann_rapm's wide shape to the nested RapmTab shape. */
function mapRapmEntry(e) {
  if (!e) return null
  return {
    off: e.off_rapm,
    def: e.def_rapm,
    total: e.total_rapm,
    off_pctile: e.off_rapm_pctile,
    def_pctile: e.def_rapm_pctile,
    total_pctile: e.total_rapm_pctile,
    poss: e.possessions_played,
  }
}

function NonHawksRapmView({ tricode, teamId, season }) {
  const [state, setState] = useState({ players: null, error: null })

  useEffect(() => {
    let cancelled = false
    setState({ players: null, error: null })

    // Fetch team roster, 1yr rapm, 3yr rapm in parallel. The roster
    // gives us name + id; the two rapm files each carry one window.
    Promise.all([
      fetch(`/team_rosters-${season}.json`).then((r) => r.json()),
      fetch(`/engelmann_rapm-1yr-${season}.json`).then((r) => r.json()),
      fetch(`/engelmann_rapm-3yr-${season}.json`).then((r) => r.json()),
    ])
      .then(([rostersFile, rapm1yr, rapm3yr]) => {
        if (cancelled) return
        // team_rosters.teams is a dict keyed by team_id (as string), not an array.
        const teamsDict = rostersFile.teams || {}
        const team = teamsDict[String(teamId)] || Object.values(teamsDict).find((t) => t && t.tricode === tricode)
        if (!team) {
          setState({ players: [], error: null })
          return
        }
        // Index both rapm files by player_id for O(1) lookup.
        const rapm1yrByPid = new Map(
          (rapm1yr.players || []).map((e) => [e.player_id, e])
        )
        const rapm3yrByPid = new Map(
          (rapm3yr.players || []).map((e) => [e.player_id, e])
        )
        const players = (team.players || []).map((p) => ({
          id: p.player_id,
          name: p.name,
          pos: p.position,
          rapm: {
            '1yr': mapRapmEntry(rapm1yrByPid.get(p.player_id)),
            '3yr': mapRapmEntry(rapm3yrByPid.get(p.player_id)),
          },
        }))
        setState({ players, error: null })
      })
      .catch((e) => !cancelled && setState({ players: null, error: e.message }))

    return () => { cancelled = true }
  }, [tricode, season])

  const { players, error } = state
  if (error) return <p className="muted">Could not load RAPM for {tricode}: {error}</p>
  if (players === null) return <p className="muted">Loading {tricode} RAPM…</p>
  if (players.length === 0) return <p className="muted">No roster found for {tricode}.</p>

  return <RapmTab players={players} />
}
