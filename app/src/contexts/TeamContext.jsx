/**
 * TeamContext — holds the user's "active team" across the whole app.
 *
 * Session 3 of the league-home-dashboard project (Dec 14, 2026). See
 * claude/handoff-dec13-session3-routing-refactor.md.
 *
 * Current behavior (step 1 of the Session 3 commit sequence):
 *   Resolution priority on every navigation —
 *     1. URL path tricode  (e.g. /ATL/..., legacy /teams/ATL/...)
 *     2. localStorage       (last picker selection)
 *     3. null               (no implicit default — consumers render a
 *                            team-agnostic state on the league home).
 *
 * Why the path wins:
 *   The league-home refactor moves team-scoped routes under /:tricode/...
 *   so the URL is now the authoritative source of "which team am I looking
 *   at" on those pages. The context's job is to read that signal and expose
 *   it to consumers that haven't yet migrated to useParams().
 *
 * What used to live here (removed in Session 3):
 *   - DEFAULT_TRICODE='ATL' fallback (steps 5+6+7)
 *   - ?team=XXX query-param plumbing (step 9) — the picker now navigates
 *     to /:tricode instead of adding a query param to the current URL.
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
 * Priority: URL path tricode > localStorage > null.
 * Invalid tricodes fall through to the next option.
 */
function resolveInitialTricode(pathname) {
  const fromPath = tricodeFromPath(pathname)
  if (fromPath) return fromPath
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
  const [activeTricode, setActiveTricodeState] = useState(() =>
    resolveInitialTricode(location.pathname)
  )

  // Keep state in sync with the URL on every navigation. If the user lands
  // on /BKN/players directly, we reflect BKN immediately. Routes without a
  // tricode in the path leave activeTricode alone — the picker (and
  // localStorage, consulted at mount) are the only other sources now.
  useEffect(() => {
    const fromPath = tricodeFromPath(location.pathname)
    if (fromPath && fromPath !== activeTricode) {
      setActiveTricodeState(fromPath)
    }
  }, [location.pathname, activeTricode])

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
    //   A) On a /:tricode[/...] page: swap the first segment in place so
    //      the user stays on the same sub-tab (/ATL/players → /BKN/players).
    //   B) On a legacy /teams/:tricode[/...] page (handled by TricodeRedirect
    //      but kept here defensively): swap the second segment. Removed when
    //      post-launch-followups #38 lands.
    //   C) Elsewhere — league-wide flat routes (/standings, /leaders, /),
    //      player profile, compare, career, box score: navigate to the bare
    //      team home /:tricode. Picking a team always lands you on that
    //      team's main page from a non-team context, per the step 9 decision.
    // All cases use `replace` so we don't flood the history stack on every
    // picker click.
    const segments = location.pathname.split('/').filter(Boolean)
    const first = segments[0]?.toUpperCase()

    if (first && TRICODE_TO_TEAM_ID[first]) {
      // Case A — /:tricode[/...]
      const rest = segments.slice(1).join('/')
      navigate(
        `/${tricode}${rest ? '/' + rest : ''}${location.search}`,
        { replace: true },
      )
      return
    }
    if (first === 'TEAMS' && segments.length >= 2 && TRICODE_TO_TEAM_ID[segments[1].toUpperCase()]) {
      // Case B — legacy /teams/:tricode[/...]
      const rest = segments.slice(2).join('/')
      navigate(
        `/teams/${tricode}${rest ? '/' + rest : ''}${location.search}`,
        { replace: true },
      )
      return
    }
    // Case C — league-wide flat route or any other non-team URL
    navigate(`/${tricode}`, { replace: true })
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
