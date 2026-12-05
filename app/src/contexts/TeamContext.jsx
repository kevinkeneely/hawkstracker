/**
 * TeamContext — holds the user's "active team" across the whole app.
 *
 * Phase 2 of the league-wide pivot (Dec 3, 2026). See
 * claude/league-wide-pivot-plan.md.
 *
 * Current behavior (Synthesis 1 — bootstrap):
 *   On first visit, defaults to Hawks (ATL). Any explicit selection is
 *   remembered in localStorage and synced to the URL as ?team=XXX. On
 *   subsequent visits (same browser), the last-selected team persists.
 *
 * TODO Synthesis 2 (Kevin's strong preference for later):
 *   Replace the Hawks-default fallback with a "no team selected" state.
 *   Tabs would show an empty state prompting the user to pick a team on
 *   the Phase 3 home page. See the pivot plan's open questions.
 *
 * Why a context and not just useSearchParams everywhere:
 *   - Single source of truth for cross-tab persistence (localStorage).
 *   - Lets us swap the data source later without touching every component.
 *     In particular: if we migrate from query-param URLs to path-based
 *     (`/teams/ATL/stats`), only this file changes. Components keep
 *     reading `useActiveTeam()` and never see the URL shape.
 *   - Lets us add an "all teams" mode (Synthesis 2 / Option C) later as
 *     a special activeTeam value (e.g. null or 'ALL') without re-plumbing.
 */

import { createContext, useContext, useEffect, useMemo, useState, useCallback } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { TRICODE_TO_TEAM_ID, teamIdFor, tricodeFor } from '../lib/teamIds'

// The storage key — namespaced so we don't collide with other apps on
// the same vercel.app subdomain (unlikely but polite).
const STORAGE_KEY = 'hawkstracker.activeTeamTricode'

// Synthesis 1 default. When we move to Synthesis 2 this becomes null and
// components opt in to a sensible "no team" rendering.
const DEFAULT_TRICODE = 'ATL'

const TeamContext = createContext(null)

/**
 * Resolve the initial active team at mount time.
 * Priority: URL ?team= param > localStorage > DEFAULT_TRICODE.
 * Invalid tricodes (unknown team) fall through to the next option.
 */
function resolveInitialTricode(searchParams) {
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
  return DEFAULT_TRICODE
}

export function TeamProvider({ children }) {
  const location = useLocation()
  const navigate = useNavigate()

  // Compute initial value once. Subsequent URL changes are handled by the
  // effect below (back/forward button support).
  const [activeTricode, setActiveTricodeState] = useState(() => {
    const params = new URLSearchParams(location.search)
    return resolveInitialTricode(params)
  })

  // Keep state in sync with URL (back/forward buttons, direct link navigation).
  useEffect(() => {
    const params = new URLSearchParams(location.search)
    const fromUrl = params.get('team')?.toUpperCase()
    if (fromUrl && TRICODE_TO_TEAM_ID[fromUrl] && fromUrl !== activeTricode) {
      setActiveTricodeState(fromUrl)
    }
  }, [location.search, activeTricode])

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
    // URL sync — two cases.
    //   A) On a `/teams/<tricode>[/...]` page the team identity lives in the
    //      path, not the query string. Swap the tricode segment in-place
    //      and drop any redundant ?team= query param. This makes the picker
    //      update the visible page immediately on team dashboards.
    //   B) Everywhere else: set ?team= on the current path (unchanged
    //      behavior — Trends, Lineups, Leaders, etc. read it via the hook).
    // Both cases use `replace` so we don't flood the history stack on every
    // switch (user expects back-button to leave the previous page, not the
    // previous team on the same page).
    const teamsMatch = location.pathname.match(/^\/teams\/[^/]+(\/.*)?$/)
    const params = new URLSearchParams(location.search)
    if (teamsMatch) {
      const rest = teamsMatch[1] || ''
      params.delete('team')
      const q = params.toString()
      navigate(`/teams/${tricode}${rest}${q ? `?${q}` : ''}`, { replace: true })
    } else {
      params.set('team', tricode)
      navigate(`${location.pathname}?${params.toString()}`, { replace: true })
    }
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
 * This is deliberately a thin shim over the context. If we migrate from
 * query-param URLs to path-based `/teams/:tricode/...` routes, this hook
 * changes (to read from useParams()) but components do not.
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
