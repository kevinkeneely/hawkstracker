import { useEffect, useState } from 'react'
import PlayerStatsTable from '../components/PlayerStatsTable'
import TeamPicker from '../components/TeamPicker'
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
// Fetches the splits file for a team to learn which player ids were
// traded on/off that team mid-season. Returns a Set of ids. Used to
// badge tracking cells as "full-season" (NBA.com doesn't publish per-team
// tracking splits for traded players — see post-launch-followups #48).
function useTradedPlayerIds(teamId, season) {
  const [ids, setIds] = useState(() => new Set())
  useEffect(() => {
    let cancelled = false
    fetch(`/team_player_stats_splits-${teamId}-${season}.json`)
      .then(async (r) => {
        if (!r.ok) throw new Error('no splits')
        const text = await r.text()
        return JSON.parse(text)  // throws on SPA fallback HTML
      })
      .then((splits) => {
        if (cancelled) return
        setIds(new Set((splits?.split_players ?? []).map((p) => p.player_id)))
      })
      .catch(() => { if (!cancelled) setIds(new Set()) })
    return () => { cancelled = true }
  }, [teamId, season])
  return ids
}

// Tags players with _tracking_full_season: true when their id is in the
// traded-player set. Used by both Hawks and non-Hawks branches so the
// badge logic in PlayerStatsTable is symmetric.
function tagTracking(players, tradedIds) {
  if (!tradedIds || tradedIds.size === 0) return players
  return players.map((p) => tradedIds.has(p.id) ? { ...p, _tracking_full_season: true } : p)
}

export default function PlayerStatsPage({ playerData }) {
  const { activeTricode, activeTeamId } = useActiveTeam()
  const isHawks = activeTeamId === HAWKS_TEAM_ID

  if (isHawks) {
    return <HawksStatsPage playerData={playerData} />
  }

    const season = playerData?.season || '2026-27'
  return (
    <>
      <div className="page-team-switcher"><TeamPicker /></div>
      <Tabs
        tabs={[
          {
            key: 'stats',
            label: 'Stats',
            content: <NonHawksStatsView tricode={activeTricode} teamId={activeTeamId} season={season} />,
          },
          {
            key: 'rapm',
            label: 'RAPM',
            content: <NonHawksRapmView tricode={activeTricode} teamId={activeTeamId} season={season} />,
          },
        ]}
      />
    </>
  )
}

/* -------- Hawks Stats tab (Dec 24, 2026) ---------------------------
   Extracted from the inline isHawks branch so it can call useTradedPlayerIds
   for symmetry with the non-Hawks path. #48: tracking cells for mid-season-
   traded players need a "full-season" badge since NBA.com doesn't publish
   per-team tracking splits. No Hawks players are traded this season, so the
   hook returns an empty set and the tagging is a no-op — but the plumbing
   is in place for whenever a Hawks player does get traded mid-season.
*/
function HawksStatsPage({ playerData }) {
  const season = playerData?.season || '2026-27'
  const tradedIds = useTradedPlayerIds(HAWKS_TEAM_ID, season)
  const taggedPlayers = tagTracking(playerData.players, tradedIds)
  return (
    <>
      <div className="page-team-switcher"><TeamPicker /></div>
      <Tabs
        tabs={[
          {
            key: 'stats',
            label: 'Stats',
            content: <PlayerStatsTable players={taggedPlayers} />,
          },
          {
            key: 'rapm',
            label: 'RAPM',
            content: <RapmTab players={playerData.players} />,
          },
        ]}
      />
    </>
  )
}

/* -------- Non-Hawks Stats tab (Phase A3, Dec 3) --------------------
   Fetches the per-team enriched file written by
   pipeline/transform_team_player_stats.py and feeds it straight into
   the same PlayerStatsTable component Hawks uses. The per-team file
   mirrors hawksData.players[] shape for every field PlayerStatsTable
   reads, so the component needs no changes.
   A2 gap: the Advanced mode's Shooting and Defense sections (shot-
   tracking + defense-tracking nested blocks) are still Hawks-only.
   Rendering falls through to '—' for every non-Hawks row in those
   two sections until Phase A2 ships.
   ----------------------------------------------------------------- */

function NonHawksStatsView({ tricode, teamId, season }) {
  const [players, setPlayers] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    let cancelled = false
    setPlayers(null); setError(null)
    // Vite's dev server returns the SPA fallback HTML (200 OK) for missing
    // public files, not a real 404. Vercel prod does the same. Rely on
    // JSON-parsability rather than the status code: anything that doesn't
    // parse as JSON is treated as "file not available for this team/season."
    //
    // post-launch-followups #42: also fetch the per-team splits file,
    // which contains Traditional-tab stats derived from game logs for
    // ONLY those players who played for multiple teams this season.
    // Merge each split entry over the matching full-season entry so the
    // team-scoped view shows per-team stats (Trae WAS = 5 games) rather
    // than full-season (Trae WAS = 15 games). Pctile fields intentionally
    // stay as full-season — per-team-split pctiles against a league pool
    // would be a tortured comparison. Advanced/hustle/tracking/custom
    // metrics (PER/FFOS/PIS/TWI+/RAPM) stay full-season too — see #46.
    const parseOrNotAvail = async (r) => {
      if (!r.ok) throw new Error(`HTTP ${r.status}`)
      const text = await r.text()
      try { return JSON.parse(text) } catch { throw new Error('NOT_AVAILABLE') }
    }
    const splitsFetch = fetch(`/team_player_stats_splits-${teamId}-${season}.json`)
      .then(parseOrNotAvail)
      .catch(() => null)  // splits file is optional (only teams with traded players)

    Promise.all([
      fetch(`/team_player_stats-${teamId}-${season}.json`).then(parseOrNotAvail),
      splitsFetch,
    ])
      .then(([base, splits]) => {
        if (cancelled) return
        const splitsById = new Map(
          (splits?.split_players ?? []).map((p) => [p.player_id, p])
        )
        const merged = (base.players || []).map((p) => {
          const split = splitsById.get(p.id)  // main file uses 'id' not 'player_id'
          return split ? { ...p, ...split, _tracking_full_season: true } : p
        })
        setPlayers(merged)
      })
      .catch((e) => !cancelled && setError(e.message))
    return () => { cancelled = true }
  }, [teamId, season])

  if (error === 'NOT_AVAILABLE') return <p className="muted">Player stats for {tricode} aren't available for the {season} season yet.</p>
  if (error) return <p className="muted">Could not load player stats for {tricode}: {error}</p>
  if (players === null) return <p className="muted">Loading {tricode} roster…</p>
  if (players.length === 0) return <p className="muted">No qualifying players for {tricode} yet.</p>

  return (
    <div className="non-hawks-player-stats">
      <PlayerStatsTable players={players} />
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
    // Helper: detect non-JSON responses (missing files that come back as the
    // SPA fallback HTML with 200 OK, both in Vite dev and Vercel prod) by
    // trying to parse the body. Required fetches reject on failure; optional
    // ones resolve to null so the caller can degrade gracefully.
    const fetchOrNull = (url, required) => fetch(url).then(async (r) => {
      if (!r.ok) {
        return required ? Promise.reject(new Error(`HTTP ${r.status}`)) : null
      }
      const text = await r.text()
      try { return JSON.parse(text) }
      catch {
        return required ? Promise.reject(new Error(`NOT_AVAILABLE:${url}`)) : null
      }
    })
    Promise.all([
      fetchOrNull(`/team_rosters-${season}.json`, true),
      fetchOrNull(`/engelmann_rapm-1yr-${season}.json`, true),
      // 3yr file only exists for the current season (2026-27). Past seasons
      // get null → NonHawksRapmView falls back to 1yr-only, same graceful
      // treatment the Hawks RAPM tab uses when a window has no data.
      fetchOrNull(`/engelmann_rapm-3yr-${season}.json`, false),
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
          ((rapm3yr && rapm3yr.players) || []).map((e) => [e.player_id, e])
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
