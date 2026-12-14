/**
 * TeamContext — holds the user's "active team" across the whole app.
 *
 * Session 3 of the league-home-dashboard project (Dec 14, 2026). See
 * claude/handoff-dec13-session3-routing-refactor.md.
 *
 * Current behavior (step 1 of the Session 3 commit sequence):
 *   Resolution priority on every navigation —
 *     1. URL path tricode  (e.g. /ATL/..., legacy /teams/ATL/...)
 *     2. URL ?team= query  (legacy fallback; killed in a later step)
 *     3. localStorage       (last picker selection)
 *     4. null               (no implicit default — consumers render a
 *                            team-agnostic state on the league home).
 *
 * Why the path wins:
 *   The league-home refactor moves team-scoped routes under /:tricode/...
 *   so the URL is now the authoritative source of "which team am I looking
 *   at" on those pages. The context's job is to read that signal and expose
 *   it to consumers that haven't yet migrated to useParams().
 *
 * What's temporary:
 *   - The ?team= query-param plumbing (Case C in setActiveTeam, step 2 of
 *     resolveInitialTricode / the pathname sync effect). Removed in a later
 *     step of this refactor once no route still relies on it.
 *   (DEFAULT_TRICODE removed in step 5+6+7 — no implicit team default
 *   anywhere now; LeagueHomePage renders on /.)
 *
 * Why a context and not just useParams() everywhere:
 *   - Single source of truth for cross-tab persistence (localStorage).
 *   - Lets consumers that aren't inside a <Route path="/:tricode/..."> tree
 *     (header, team picker, components reused on both flat and team-scoped
 *     pages) still read the active team without plumbing it through props.
 *   - Lets us add an "all teams" mode later as a special activeTeam value
 *     without re-plumbing every consumer.
 */

import { createContext, useContext, useEffect, useMemo, useState, useCallback } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { TRICODE_TO_TEAM_ID, teamIdFor, tricodeFor } from '../lib/teamIds'

// Storage key — namespaced so we don't collide with other apps on
// the same vercel.app subdomain (unlikely but polite).
const STORAGE_KEY = 'hawkstracker.activeTeamTricode'

// No implicit default. On routes that don't carry a tricode in the URL
// (today's flat /players, /standings, and the league home at /),
// activeTricode is null and consumers render a team-agnostic state.
// localStorage is the only "last selected" memory — honored when nothing
// is in the URL, but we don't fall back to Hawks when storage is empty.

const TeamContext = createContext(null)

/**
 * Parse an active tricode out of the URL path, if the route carries one.
 *
 * Accepts two shapes:
 *   - /:tricode[/...]          — new scheme (added in step 2 of Session 3)
 *   - /teams/:tricode[/...]    — legacy scheme (kept during the one-release
 *                                redirect window; see post-launch-followups #38)
 *
 * Returns the uppercase tricode if the first/second segment resolves to a
 * known team, otherwise null. Guarding on TRICODE_TO_TEAM_ID is what keeps
 * `/standings`, `/players`, `/leaders`, etc. from being mis-read as tricode
 * routes.
 */
function tricodeFromPath(pathname) {
  const segments = pathname.split('/').filter(Boolean)
  if (segments.length === 0) return null
  const first = segments[0].toUpperCase()
  if (TRICODE_TO_TEAM_ID[first]) return first
  if (first === 'TEAMS' && segments.length >= 2) {
    const second = segments[1].toUpperCase()
    if (TRICODE_TO_TEAM_ID[second]) return second
  }
  return null
}

/**
 * Resolve the initial active team at mount time.
 * Priority: URL path tricode > URL ?team= query > localStorage > DEFAULT_TRICODE.
 * Invalid tricodes fall through to the next option.
 */
function resolveInitialTricode(pathname, searchParams) {
  const fromPath = tricodeFromPath(pathname)
  if (fromPath) return fromPath
  const fromUrl = searchParams.get('team')?.toUpperCase()
  if (fromUrl && TRICODE_TO_TEAM_ID[fromUrl]) {
    return fromUrl
  }
  try {
    const fromStorage = localStorage.getItem(STORAGE_KEY)
    if (fromStorage && TRICODE_TO_TEAM_ID[fromStorage]) {
      return fromStorage
    }
  } catch {
    // localStorage disabled (private browsing on some browsers) — ignore
  }
  return null
}

export function TeamProvider({ children }) {
  const location = useLocation()
  const navigate = useNavigate()

  // Compute initial value once. Subsequent URL changes are handled by the
  // effect below (back/forward button support, direct links).
  const [activeTricode, setActiveTricodeState] = useState(() => {
    const params = new URLSearchParams(location.search)
    return resolveInitialTricode(location.pathname, params)
  })

  // Keep state in sync with the URL on every navigation. Path tricode wins
  // over the ?team= fallback — if a user lands on /BKN/players directly, we
  // must reflect BKN immediately, even if ?team=ATL was previously stored.
  useEffect(() => {
    const fromPath = tricodeFromPath(location.pathname)
    if (fromPath) {
      if (fromPath !== activeTricode) setActiveTricodeState(fromPath)
      return
    }
    const params = new URLSearchParams(location.search)
    const fromUrl = params.get('team')?.toUpperCase()
    if (fromUrl && TRICODE_TO_TEAM_ID[fromUrl] && fromUrl !== activeTricode) {
      setActiveTricodeState(fromUrl)
    }
  }, [location.pathname, location.search, activeTricode])

  // setActiveTeam: writes state, persists to localStorage, syncs URL.
  // Accepts tricode (preferred) or team_id.
  const setActiveTeam = useCallback((tricodeOrId) => {
    let tricode = tricodeOrId
    if (typeof tricodeOrId === 'number') {
      tricode = tricodeFor(tricodeOrId)
    }
    if (!tricode || !TRICODE_TO_TEAM_ID[tricode]) {
      return // ignore invalid values rather than throwing
    }
    setActiveTricodeState(tricode)
    try {
      localStorage.setItem(STORAGE_KEY, tricode)
    } catch {
      // localStorage disabled — state still updates in-memory
    }

    // URL sync — three cases:
    //   A) On a /:tricode[/...] page (new scheme): swap the first segment.
    //      Dead code until step 2 adds these routes; included now so this
    //      file doesn't need a second edit when they land.
    //   B) On a /teams/:tricode[/...] page (legacy): swap the second
    //      segment. Matches today's behavior exactly.
    //   C) Elsewhere: set ?team= on the current path (flat-route behavior).
    //      Removed in a later Session 3 step when the query-param plumbing
    //      goes away.
    // All cases use `replace` so we don't flood the history stack on every
    // picker click.
    const segments = location.pathname.split('/').filter(Boolean)
    const first = segments[0]?.toUpperCase()
    const params = new URLSearchParams(location.search)

    if (first && TRICODE_TO_TEAM_ID[first]) {
      // Case A — /:tricode[/...]
      const rest = segments.slice(1).join('/')
      params.delete('team')
      const q = params.toString()
      navigate(
        `/${tricode}${rest ? '/' + rest : ''}${q ? `?${q}` : ''}`,
        { replace: true },
      )
      return
    }
    if (first === 'TEAMS' && segments.length >= 2 && TRICODE_TO_TEAM_ID[segments[1].toUpperCase()]) {
      // Case B — /teams/:tricode[/...]
      const rest = segments.slice(2).join('/')
      params.delete('team')
      const q = params.toString()
      navigate(
        `/teams/${tricode}${rest ? '/' + rest : ''}${q ? `?${q}` : ''}`,
        { replace: true },
      )
      return
    }
    // Case C — flat route
    params.set('team', tricode)
    navigate(`${location.pathname}?${params.toString()}`, { replace: true })
  }, [location.pathname, location.search, navigate])

  const value = useMemo(() => ({
    activeTricode,
    activeTeamId: teamIdFor(activeTricode),
    setActiveTeam,
  }), [activeTricode, setActiveTeam])

  return <TeamContext.Provider value={value}>{children}</TeamContext.Provider>
}

/**
 * useActiveTeam — the hook every component should use to read the team.
 *
 * Thin shim over the context. Components inside a /:tricode/... route tree
 * can also read useParams().tricode directly; both will agree because the
 * provider's effect keeps context in sync with the path.
 */
export function useActiveTeam() {
  const ctx = useContext(TeamContext)
  if (!ctx) {
    // Fail loudly in dev; in prod the TeamProvider is always mounted at
    // the root so this should never fire unless main.jsx changes.
    throw new Error('useActiveTeam must be used inside <TeamProvider>')
  }
  return ctx
}
