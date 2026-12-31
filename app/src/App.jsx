import { useEffect, useLayoutEffect, useState, useRef } from 'react'
import CustomDropdown from './components/CustomDropdown.jsx'
import HustleHoopsLogo from './components/HustleHoopsLogo.jsx'
import MobileHeaderSearch from './components/MobileHeaderSearch.jsx'
import { Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate, useParams } from 'react-router-dom'
import { createPortal } from 'react-dom'
import PlayerStatsPage from './pages/PlayerStatsPage'
import TeamPicker from './components/TeamPicker'
import { useActiveTeam } from './contexts/TeamContext'
import { fullNameFor, TRICODE_TO_TEAM_ID } from './lib/teamIds'
import StandingsPage from './pages/StandingsPage'
import ResultsPage from './pages/ResultsPage'
import { SHOW_PROJECTIONS } from './config/features'
import PlayerProfilePage from './pages/PlayerProfilePage'
import TeamHomePage from './pages/TeamHomePage'
import LeadersPage from './pages/LeadersPage'
import HimPage from './pages/HimPage'
import MethodologyHimPage from './pages/MethodologyHimPage'
import TrendsPage from './pages/TrendsPage'
import LineupsPage from './pages/LineupsPage'
import SplitsPage from './pages/SplitsPage'
import TeamSplitsPage from './pages/TeamSplitsPage'
import Footer from './components/Footer'
import BoxScorePage from './pages/BoxScorePage'
import ShootingPage from './pages/advanced/ShootingPage'
import DefensePage from './pages/advanced/DefensePage'
import PlaymakingPage from './pages/advanced/PlaymakingPage'
import HustlePage from './pages/advanced/HustlePage'
import ComparePage from './pages/ComparePage'
import CareerPage from './pages/CareerPage'
import LeagueHomePage from './pages/LeagueHomePage'
import InsightsPage from './pages/InsightsPage'
import { Analytics } from '@vercel/analytics/react'

const HAWKS_TEAM_ID = 1610612737

// Seasons the dashboard knows about. Auto-computed from today's date
// — July 1 flip, matching the pipeline's SEASON cutover. Oldest season
// in the list is 2024-25 (extended Session 11); newest
// is whatever today's date resolves to. Newest-first for dropdown order.
//
// No manual edit needed at season flip. The existing data-exists guard
// below (setSeason fallback when the current season has no players yet)
// handles the July–October empty-data window gracefully: users see the
// most recent season with real data as the default.
function computeSeasons() {
  const today = new Date()
  const month = today.getMonth() + 1  // 1-12
  const year  = today.getFullYear()
  const startYear = month >= 7 ? year : year - 1
  const fmt = (y) => `${y}-${String(y + 1).slice(-2)}`
  const current = startYear
  const list = []
  // Session 11 (Dec 30 2026): extended back to 2024-25 after building
  // hawksData-2024-25.json from the 20-file resumable backfill.
  for (let y = current; y >= 2024; y--) list.push(fmt(y))
  return list
}
const SEASONS = computeSeasons()
const CURRENT_SEASON = SEASONS[0]
const isValidSeason = (s) => SEASONS.includes(s)

function formatUpdatedAt(iso) {
  try {
    const d = new Date(iso)
    return d.toLocaleString('en-US', {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
      timeZone: 'America/New_York',
      timeZoneName: 'short',
    })
  } catch {
    return iso
  }
}

function App() {
  const [season, setSeason] = useState(null) // null = still deciding default
  const [playerData, setPlayerData] = useState(null)
  const [teamData, setTeamData] = useState(null)
  const [standingsData, setStandingsData] = useState(null)
  const [leagueBaseline, setLeagueBaseline] = useState(null)
  const [leaderboards, setLeaderboards] = useState(null)
  const [himData, setHimData] = useState(null)
  const [gameLogs, setGameLogs] = useState(null)
  const [onoff, setOnoff] = useState(null)
  const [error, setError] = useState(null)

  const [theme, setTheme] = useState(() => {
    // Dec 1: default to 'light' for all new visitors (was: match OS prefers-color-scheme).
    // The Nov 30 redesign made light mode the primary look — we want first-time visitors
    // to see it. Returning visitors who've ever toggled keep their choice via localStorage.
    if (typeof window === 'undefined') return 'light'
    const stored = localStorage.getItem('theme')
    if (stored === 'light' || stored === 'dark') return stored
    return 'light'
  })

  useLayoutEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    localStorage.setItem('theme', theme)
  }, [theme])

  const toggleTheme = () => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))

  // Resolve the season on first mount:
  //   1. ?season=... URL param wins (shareable deep links).
  //   2. localStorage next (sticky across visits).
  //   3. Smart default: peek at the current season's hawksData. If it's empty
  //      (early-season), fall back to the most recent completed season.
  useEffect(() => {
    const urlSeason = new URLSearchParams(window.location.search).get('season')
    if (isValidSeason(urlSeason)) { setSeason(urlSeason); return }

    let stored = null
    try { stored = localStorage.getItem('season') } catch {}
    if (isValidSeason(stored)) { setSeason(stored); return }

    fetch(`/hawksData-${CURRENT_SEASON}.json`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setSeason(d?.players?.length ? CURRENT_SEASON : SEASONS[1]))
      .catch(() => setSeason(SEASONS[1]))
  }, [])

  // When the user picks a different season, write it to URL + localStorage so
  // the choice sticks and is shareable. Guarded on `season` so this doesn't
  // fire with the initial `null`.
  useEffect(() => {
    if (!season) return
    const url = new URL(window.location.href)
    if (url.searchParams.get('season') !== season) {
      url.searchParams.set('season', season)
      window.history.replaceState({}, '', url)
    }
    try { localStorage.setItem('season', season) } catch {}
  }, [season])

  // Load (or re-load) the five data files whenever season changes. Clears the
  // previous season's data first so the UI shows "Loading…" during the switch
  // rather than momentarily mixing seasons.
  useEffect(() => {
    if (!season) return
    setPlayerData(null)
    setTeamData(null)
    setStandingsData(null)
    setLeagueBaseline(null)
    setLeaderboards(null)
    setHimData(null)
    setGameLogs(null)
    setOnoff(null)
    setError(null)

    Promise.all([
      fetch(`/hawksData-${season}.json`).then((r) => {
        if (!r.ok) throw new Error(`Failed to load hawksData-${season}.json (${r.status})`)
        return r.json()
      }),
      fetch(`/teamStatsData-${season}.json`).then((r) => {
        if (!r.ok) throw new Error(`Failed to load teamStatsData-${season}.json (${r.status})`)
        return r.json()
      }),
      fetch(`/standingsData-${season}.json`).then((r) => {
        if (!r.ok) throw new Error(`Failed to load standingsData-${season}.json (${r.status})`)
        return r.json()
      }),
      // Baseline is optional — profile page handles null gracefully if it's missing
      fetch(`/league_shot_baseline-${season}.json`)
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
      // Leaderboards file is optional — Leaders page handles null gracefully
      fetch(`/league_leaderboards-${season}.json`)
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
      // Game logs file is optional — Trends page handles null gracefully
      fetch(`/game_logs-${season}.json`)
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
      // On/off splits — optional. Used by PlayerProfilePage (Hawks-scoped
      // today). LineupsPage and TrendsPage self-fetch their own per-team
      // on/off via useActiveTeam (LineupsPage as of the Dec 3 PM ship,
      // TrendsPage as of Dec 5 — Phase 2 league-wide pivot).
      fetch(`/lineups/${season}/latest-onoff.json`)
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
      // HIM leaderboard — optional; HimPage handles null gracefully.
      fetch(`/him-${season}.json`)
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
    ])
      .then(([players, teams, standings, baseline, lboards, logs, oo, him]) => {
        setPlayerData(players)
        setTeamData(teams)
        setStandingsData(standings)
        setLeagueBaseline(baseline)
        setLeaderboards(lboards)
        setGameLogs(logs)
        setOnoff(oo)
        setHimData(him)
      })
      .catch((err) => setError(err.message))
  }, [season])

  const { activeTricode } = useActiveTeam()
  const location = useLocation()
  // Site title tracks the active team ("Hawks Tracker", "Lakers Tracker",
  // "Trail Blazers Tracker") until the site itself is renamed — see Phase 7
  // of the league-wide pivot plan. Applies to the visible <h1> below and
  // the browser tab <title> via the effect further down.
  // Dec 14 PM: the site title is always "Hoops Tracker" everywhere — the
  // unified brand reads better as the user clicks between the league home
  // and team pages. The subtitle still flips to the team's name on
  // /:tricode/* so there's a "where am I now" cue below the title.
  // showTeamChrome still gates the team-scoped nav tabs (Team Stats, Player
  // Stats, Lineups, Trends, Scatterplots) so the chrome on `/` stays
  // league-only even with a team in localStorage.
  const isLeagueHome = location.pathname === '/'
  const showTeamChrome = !isLeagueHome && !!activeTricode
  const siteTitle = 'Hustle Hoops'

  useEffect(() => {
    document.title = siteTitle
  }, [siteTitle])
  const loaded = season && playerData && teamData && standingsData

  return (
    <main>
      {/* Dec 23, 2026: .header-bar lives OUTSIDE <header> now so its
          containing block is <main> (the full page scroll height).
          Previously it sat inside <header>, which meant position: sticky
          only worked until <header> (bar + subtitle + updated line)
          scrolled fully out of view — about one screen's worth. Now the
          sticky anchor extends the whole page.
          Dec 22, 2026 header restructure (Option B): logo upper-left,
          nav inline, utilities far-right on desktop (>=1025px). Below
          that, the existing stacked layout kicks in via the mobile
          media query on .header-actions-row — logo sits centered
          above everything, utilities row on top. */}
      <div className="header-bar">
          <Link to="/" className="header-logo-link" aria-label={siteTitle}>
            <h1 className="site-title"><HustleHoopsLogo /></h1>
          </Link>

          {/* Mobile-only player search — sits between logo and hamburger.
              Hidden on desktop via CSS since the desktop header already has
              TeamPicker + full nav. Reuses the leaderboards players list
              that's already loaded for Compare/Leaders — no extra fetch. */}
          <MobileHeaderSearch players={leaderboards?.players || []} />

          <nav className="tabs">
          {/* Dec 23, 2026: Team Stats / Player Stats / Lineups are ALWAYS
              shown in nav now (previously gated by showTeamChrome). When a
              user hasn't picked a team, the links fall back to the stored
              last-viewed team via useActiveTeam (localStorage), else ATL.
              Per-page TeamPicker lets them switch teams easily once on-page. */}
            <NavLink
              to={`/${activeTricode || 'ATL'}`}
              className={() => {
                // Active only on the bare team home /:tricode —
                // /:tricode/players is Player Stats, etc.
                const segments = location.pathname.split('/').filter(Boolean)
                const firstIsTricode = segments[0] && TRICODE_TO_TEAM_ID[segments[0].toUpperCase()]
                const onTeamStats = firstIsTricode && segments.length === 1
                return `tab${onTeamStats ? ' active' : ''}`
              }}
            >Team Stats</NavLink>
            <NavLink
              to={`/${activeTricode || 'ATL'}/players`}
              className={({ isActive }) => `tab${isActive ? ' active' : ''}`}
            >Player Stats</NavLink>
            <NavLink
              to={`/${activeTricode || 'ATL'}/lineups`}
              className={({ isActive }) => `tab${isActive ? ' active' : ''}`}
            >Lineups</NavLink>
            <NavLink
              to="/him"
              className={({ isActive }) => `tab${isActive ? ' active' : ''}`}
            >HIM</NavLink>
            <NavLink
              to="/splits"
              className={({ isActive }) => {
                const p = window.location.pathname
                const onTeamSplits = /^\/[A-Za-z]{3}\/splits$/.test(p)
                return `tab${(isActive || onTeamSplits) ? ' active' : ''}`
              }}
            >Splits</NavLink>
            <StandingsTab />
            <MoreTab />
          </nav>

          <div className="header-utilities header-actions-row">
            <div className="header-actions header-actions-left">
              <a
                href="https://x.com/KevinKeneely1"
                target="_blank"
                rel="noopener noreferrer"
                className="header-btn header-btn-x"
                aria-label="Follow @KevinKeneely1 on X"
              >
                <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true">
                  <path d="M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.254 2.25H8.08l4.713 6.231zm-1.161 17.52h1.833L7.084 4.126H5.117z" />
                </svg>
              </a>
              <button
                type="button"
                onClick={toggleTheme}
                className="header-btn header-btn-theme"
                aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`}
              >
                {theme === 'dark' ? 'Light mode' : 'Dark mode'}
              </button>
            </div>
            <div className="header-actions header-actions-right">
              <TeamPicker />
              <CustomDropdown
                value={season ?? CURRENT_SEASON}
                onChange={setSeason}
                options={SEASONS.map((s) => ({ value: s, label: s }))}
                className="header-btn header-btn-season"
                ariaLabel="Select season"
                disabled={!season}
              />
            </div>
          </div>

          {/* Mobile hamburger — only visible at <=1024px via CSS.
              Holds all nav tabs + utilities; the desktop .tabs and
              .header-utilities above are hidden on mobile.
              Dec 22, 2026 — Option B mobile restructure. */}
          <MobileHamburgerMenu
            showTeamChrome={showTeamChrome}
            activeTricode={activeTricode}
            theme={theme}
            toggleTheme={toggleTheme}
            season={season}
            setSeason={setSeason}
        />
      </div>

      <header>
        <p className="header-subtitle">{showTeamChrome
            ? `${fullNameFor(activeTricode)} ${playerData?.season ?? season ?? '2025–26'} season dashboard`
            : `NBA ${playerData?.season ?? season ?? '2025–26'} season dashboard`}</p>
        {leaderboards?.generated_at && (
          <p className="last-updated">Updated {formatUpdatedAt(leaderboards.generated_at)}</p>
        )}
      </header>
      <section>
        {error && <p>Error: {error}</p>}
        {!error && !loaded && <p>Loading…</p>}
        {loaded && (
          <Routes>
            <Route path="/" element={<LeagueHomePage standingsData={standingsData} teamData={teamData} season={season} currentSeason={CURRENT_SEASON}  leaderboards={leaderboards} />} />
            <Route path="/insights" element={<InsightsPage leagueLeaderboards={leaderboards} season={season} />} />
            <Route path="/standings" element={<StandingsPage standingsData={standingsData} season={season} />} />
            <Route path="/splits" element={<SplitsPage season={season} />} />
            {SHOW_PROJECTIONS && <Route path="/results" element={<ResultsPage season={season} />} />}
            <Route path="/leaders" element={<LeadersPage leaderboards={leaderboards} playerData={playerData} />} />
            <Route path="/him" element={<HimPage himData={himData} season={season} />} />
            <Route path="/methodology/him" element={<MethodologyHimPage />} />
            <Route path="/players/:id" element={<PlayerProfilePage playerData={playerData} season={season} leagueBaseline={leagueBaseline} gameLogs={gameLogs} onoff={onoff} />} />
            <Route path="/compare/:ids" element={<ComparePage playerData={playerData} season={season} leagueBaseline={leagueBaseline} />} />
            <Route path="/career/:playerId" element={<CareerPage playerData={playerData} season={season} />} />
            <Route path="/games/:id" element={<BoxScorePage season={season} playerData={playerData} />} />
            {/* Session 3 — team-scoped routes under /:tricode/... Flat
                equivalents (/players, /lineups, etc.) removed in step 9.
                ValidTricode guards unknown tricodes so /xyz/players falls
                through to / rather than rendering ATL. */}
            <Route path="/:tricode" element={<ValidTricode><TeamHomePage teamData={teamData} standingsData={standingsData} season={season} isCurrentSeason={season === CURRENT_SEASON} /></ValidTricode>} />
            <Route path="/:tricode/players"    element={<ValidTricode><PlayerStatsPage playerData={playerData} /></ValidTricode>} />
            <Route path="/:tricode/lineups"    element={<ValidTricode><LineupsPage season={season} /></ValidTricode>} />
            <Route path="/:tricode/splits"     element={<ValidTricode><TeamSplitsPage season={season} /></ValidTricode>} />
            <Route path="/:tricode/trends"     element={<ValidTricode><TrendsPage teamData={teamData} season={season} /></ValidTricode>} />
            <Route path="/:tricode/shooting"   element={<ValidTricode><ShootingPage   playerData={playerData} season={season} /></ValidTricode>} />
            <Route path="/:tricode/defense"    element={<ValidTricode><DefensePage    playerData={playerData} season={season} /></ValidTricode>} />
            <Route path="/:tricode/playmaking" element={<ValidTricode><PlaymakingPage playerData={playerData} season={season} /></ValidTricode>} />
            <Route path="/:tricode/hustle"     element={<ValidTricode><HustlePage     playerData={playerData} season={season} /></ValidTricode>} />
          </Routes>
        )}
      </section>
      <Footer />
      <Analytics />
    </main>
  )
}

export default App

// ValidTricode — gate for the new /:tricode/* routes added in Session 3 step 2.
// React Router's /:tricode pattern matches any single segment, so without a
// guard an unknown tricode like /xyz/players would render TeamHomePage with
// whatever team the context defaulted to. This wrapper reads the param,
// case-normalizes it, and either renders children (known team) or redirects
// to / (unknown). Case-insensitive match so /atl/players and /ATL/players
// both work; URL stays as the user typed it (no canonicalization churn).
function ValidTricode({ children }) {
  const { tricode } = useParams()
  const upper = tricode?.toUpperCase()
  if (!upper || !TRICODE_TO_TEAM_ID[upper]) {
    return <Navigate to="/" replace />
  }
  return children
}


/* ─── StandingsTab ───────────────────────────────────────────────
 * Dropdown-style nav tab: clicking it opens a menu with Standings +
 * Results. Same viewport-positioned pattern as MoreTab so it doesn't
 * get clipped by the horizontally-scrolling .tabs container on mobile.
 * Active for both /standings and /results. Opened Dec 8, 2026 as part
 * of the v1 Results-view build (post-launch-followups-part2.md).
 */

/**
 * useHoverOpen — shared hover-to-open behavior for the StandingsTab +
 * MoreTab dropdowns. Only active on devices that report (hover: hover)
 * and (pointer: fine) — i.e. desktop with a mouse. On touch devices the
 * returned handlers are no-ops so the existing click-to-open still works.
 *
 * Call with a setter for the `open` state. Returns handlers to spread onto
 * the wrapper and the portaled menu (both — so moving the cursor from the
 * button into the menu keeps it open). Uses a short close-timer so brief
 * gaps between button and menu don't dismiss.
 */
/**
 * clampMenuRight — keep a portaled dropdown on-screen on narrow viewports.
 * Input: the natural `right` value (viewport-width − button-right) that the
 * caller wants to use. Output: clamped so the menu's left edge stays
 * ≥ GUTTER from the viewport's left edge, and its right edge stays
 * ≥ GUTTER from the viewport's right edge.
 *
 * Uses a fixed EST_MENU_WIDTH upper bound (200 — safely above the
 * .more-tab-menu min-width of 160 plus padding) to avoid a second render
 * tick just to measure the menu precisely.
 */
function clampMenuRight(rawRight) {
  const GUTTER = 8
  const EST_MENU_WIDTH = 200
  if (typeof window === 'undefined') return rawRight
  const maxRight = Math.max(GUTTER, window.innerWidth - EST_MENU_WIDTH - GUTTER)
  return Math.max(GUTTER, Math.min(rawRight, maxRight))
}

function useHoverOpen(setOpen) {
  const supportsHover = useRef(
    typeof window !== 'undefined'
      && window.matchMedia
      && window.matchMedia('(hover: hover) and (pointer: fine)').matches
  )
  const closeTimerRef = useRef(null)
  useEffect(() => () => {
    if (closeTimerRef.current) clearTimeout(closeTimerRef.current)
  }, [])

  const onEnter = () => {
    if (!supportsHover.current) return
    if (closeTimerRef.current) {
      clearTimeout(closeTimerRef.current)
      closeTimerRef.current = null
    }
    setOpen(true)
  }
  const onLeave = () => {
    if (!supportsHover.current) return
    closeTimerRef.current = setTimeout(() => setOpen(false), 150)
  }
  return { onMouseEnter: onEnter, onMouseLeave: onLeave }
}

/**
 * MobileHamburgerMenu — hamburger button + right-slide-in drawer for mobile.
 * Only visible at <1025px viewports (see .mobile-hamburger-btn CSS). The
 * drawer carries ALL nav tabs + utilities since the desktop header bar is
 * hidden on mobile. Matches the Dunks & Threes pattern Kevin referenced.
 *
 * Dec 22, 2026 — shipped with Option B mobile restructure.
 */
function MobileHamburgerMenu({ showTeamChrome, activeTricode, theme, toggleTheme, season, setSeason }) {
  const location = useLocation()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)

  // Scroll-lock the page body while drawer is open so touch-scroll
  // doesn't bleed through to the dimmed background.
  useEffect(() => {
    if (open) {
      const prev = document.body.style.overflow
      document.body.style.overflow = 'hidden'
      return () => { document.body.style.overflow = prev }
    }
  }, [open])

  // Close on Escape
  useEffect(() => {
    if (!open) return
    const onKey = (e) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open])

  // Close on route change
  useEffect(() => { setOpen(false) }, [location.pathname])

  // All nav items flattened (dropdowns from desktop become inline items here)
  const advancedPaths = new Set(['shooting', 'defense', 'playmaking', 'hustle'])
  const scatterTricode = activeTricode || 'ATL'
  // Dec 23, 2026: Team Stats / Player Stats / Lineups are ALWAYS in the
  // mobile drawer now. Falls back to ATL when no stored team.
  const teamTricode = activeTricode || 'ATL'
  const navItems = [
    { to: `/${teamTricode}`, label: 'Team Stats', match: (p) => {
        const seg = p.split('/').filter(Boolean)
        const firstIsTricode = seg[0] && TRICODE_TO_TEAM_ID[seg[0].toUpperCase()]
        return firstIsTricode && seg.length === 1
      } },
    { to: `/${teamTricode}/players`, label: 'Player Stats', match: (p) => p.endsWith('/players') },
    { to: `/${teamTricode}/lineups`, label: 'Lineups',      match: (p) => p.endsWith('/lineups') },
    { to: '/him',       label: 'HIM',       match: (p) => p === '/him' || p === '/methodology/him' },
    { to: '/splits',    label: 'Splits',    match: (p) => p === '/splits' || /^\/[A-Za-z]{3}\/splits$/.test(p) },
    { to: '/standings', label: 'Standings', match: (p) => p === '/standings' },
    { to: '/insights',  label: 'Insights',  match: (p) => p === '/insights' },
    { to: `/${scatterTricode}/shooting`, label: 'Scatterplots', match: (p) => {
        const seg = p.split('/').filter(Boolean)
        return seg.length === 2 && advancedPaths.has(seg[1]) && TRICODE_TO_TEAM_ID[seg[0].toUpperCase()]
      } },
    { to: '/leaders',   label: 'Leaders',   match: (p) => p === '/leaders' },
  ]

  return (
    <>
      <button
        type="button"
        className="mobile-hamburger-btn"
        onClick={() => setOpen(true)}
        aria-label="Open menu"
        aria-expanded={open}
      >
        <span /><span /><span />
      </button>

      {open && (
        <>
          <div
            className="mobile-drawer-overlay"
            onClick={() => setOpen(false)}
            aria-hidden="true"
          />
          <aside className="mobile-drawer" role="dialog" aria-modal="true" aria-label="Menu">
            <div className="mobile-drawer-head">
              <button
                type="button"
                className="mobile-drawer-close"
                onClick={() => setOpen(false)}
                aria-label="Close menu"
              >
                ✕
              </button>
            </div>

            <nav className="mobile-drawer-nav" aria-label="Site navigation">
              {navItems.map((item) => (
                <button
                  key={item.to}
                  type="button"
                  className={`mobile-drawer-item ${item.match(location.pathname) ? 'active' : ''}`}
                  onClick={() => { setOpen(false); navigate(item.to) }}
                >
                  {item.label}
                </button>
              ))}
            </nav>

            <div className="mobile-drawer-utils">
              <TeamPicker />
              <CustomDropdown
                value={season ?? CURRENT_SEASON}
                onChange={setSeason}
                options={SEASONS.map((s) => ({ value: s, label: s }))}
                className="header-btn header-btn-season"
                ariaLabel="Select season"
                disabled={!season}
              />
              <button
                type="button"
                onClick={toggleTheme}
                className="header-btn header-btn-theme"
                aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`}
              >
                {theme === 'dark' ? 'Light mode' : 'Dark mode'}
              </button>
              <a
                href="https://x.com/KevinKeneely1"
                target="_blank"
                rel="noopener noreferrer"
                className="header-btn header-btn-x"
                aria-label="Follow @KevinKeneely1 on X"
              >
                <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true">
                  <path d="M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.254 2.25H8.08l4.713 6.231zm-1.161 17.52h1.833L7.084 4.126H5.117z" />
                </svg>
                <span className="mobile-drawer-x-label">Follow on X</span>
              </a>
            </div>
          </aside>
        </>
      )}
    </>
  )
}


function StandingsTab() {
  const location = useLocation()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const containerRef = useRef(null)
  const hoverHandlers = useHoverOpen(setOpen)

  // Dec 22, 2026: Results item hidden with SHOW_PROJECTIONS off (model
  // being perfected in private). When flag flips back on it reappears.
  const items = [
    { to: '/standings', label: 'Standings', match: (p) => p === '/standings' },
    ...(SHOW_PROJECTIONS
      ? [{ to: '/results', label: 'Results', match: (p) => p === '/results' }]
      : []),
  ]
  const isActive = items.some((it) => it.match(location.pathname))

  // With SHOW_PROJECTIONS off there's only one item (Standings) so a
  // dropdown of one would be weird — render a plain tab link instead.
  if (items.length === 1) {
    const only = items[0]
    return (
      <button
        type="button"
        className={`tab ${only.match(location.pathname) ? 'active' : ''}`}
        onPointerDown={(e) => { e.stopPropagation(); navigate(only.to) }}
      >
        {only.label}
      </button>
    )
  }

  useEffect(() => {
    if (!open) return
    function onDown(e) {
      if (!containerRef.current) return
      if (containerRef.current.contains(e.target)) return
      if (e.target.closest && e.target.closest('.more-tab-menu')) return
      setOpen(false)
    }
    function onKey(e) { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('pointerdown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  function selectItem(to) { setOpen(false); navigate(to) }

  const buttonRef = useRef(null)
  const [menuPos, setMenuPos] = useState(null)
  useEffect(() => {
    if (!open || !buttonRef.current) { setMenuPos(null); return }
    const r = buttonRef.current.getBoundingClientRect()
    setMenuPos({ top: Math.round(r.bottom + 4), right: Math.round(clampMenuRight(window.innerWidth - r.right)) })
  }, [open])

  return (
    <div className="more-tab-wrap" ref={containerRef} {...hoverHandlers}>
      <button
        ref={buttonRef}
        type="button"
        className={`tab more-tab-button ${isActive ? 'active' : ''}`}
        onPointerDown={(e) => { e.stopPropagation(); setOpen((v) => !v) }}
        aria-haspopup="menu"
        aria-expanded={open}
      >
        Standings
        <span className="more-tab-caret" aria-hidden="true">{open ? '▴' : '▾'}</span>
      </button>
      {open && menuPos && createPortal(
        <div
          className="more-tab-menu"
          role="menu"
          style={{ position: 'fixed', top: `${menuPos.top}px`, right: `${menuPos.right}px`, zIndex: 9999 }}
          {...hoverHandlers}
        >
          {items.map((it) => (
            <button
              key={it.to}
              type="button"
              role="menuitem"
              className={`more-tab-item ${it.match(location.pathname) ? 'active' : ''}`}
              onPointerDown={(e) => { e.stopPropagation(); selectItem(it.to) }}
            >
              {it.label}
            </button>
          ))}
        </div>,
        document.body
      )}
    </div>
  )
}

function _AdvancedDropdown_OLD() {
  const navigate = useNavigate()
  const location = useLocation()
  const items = [
    { value: '',             label: 'Advanced ▾' },
    { value: '/shooting',    label: 'Shooting'    },
    { value: '/defense',     label: 'Defense'     },
    { value: '/playmaking',  label: 'Playmaking'  },
    { value: '/hustle',      label: 'Hustle'      },
  ]
  const isActive = items.slice(1).some((i) => location.pathname === i.value)
  // Reset the dropdown back to the placeholder label after navigation so it
  // visually matches the other tabs — the active route is highlighted via
  // the .active class, not the <select>'s own selected value.
  const value = ''
  return (
    <CustomDropdown
      className={`tab tab-advanced-dropdown ${isActive ? 'active' : ''}`}
      value={value}
      onChange={(v) => { if (v) navigate(v) }}
      options={items.map((item) => ({ value: item.value, label: item.label }))}
      ariaLabel="More"
    />
  )
}

/**
 * MoreTab — click-to-open dropdown holding the less-frequently-used tabs
 * (Trends, Scatterplots, Leaders). The button shows an active style
 * whenever the current route lives inside the dropdown's children, so
 * the user can tell which parent group they're in.
 *
 * Nov 29: top-level nav consolidated from 7 tabs to 5, with these three
 * moved under this dropdown to reduce header clutter on narrow screens.
 */
function MoreTab() {
  const location = useLocation()
  const navigate = useNavigate()
  const { activeTricode } = useActiveTeam()
  // Step 10b — mirror the App chrome gate: on the league home, drop the
  // team-scoped items even if a team is stored in localStorage.
  const showTeamItems = location.pathname !== '/' && !!activeTricode
  const [open, setOpen] = useState(false)
  const containerRef = useRef(null)
  const hoverHandlers = useHoverOpen(setOpen)

  // Dec 23, 2026: Trends now always shows in the dropdown, matching the
  // Dec 23 nav restructure where team-scoped tabs (Team Stats / Player
  // Stats / Lineups) stopped being hidden on the league home. Falls back
  // to ATL when no active team — same pattern Scatterplots uses below.
  // Insights + Leaders are league-wide and always present either way.
  const advancedPaths = new Set(['shooting', 'defense', 'playmaking', 'hustle'])
  const teamTricode = activeTricode || 'ATL'
  const items = [
    { to: '/insights', label: 'Insights',    match: (p) => p === '/insights' },
    { to: `/${teamTricode}/trends`, label: 'Trends', match: (p) => {
        const seg = p.split('/').filter(Boolean)
        return seg.length === 2 && seg[1] === 'trends' && TRICODE_TO_TEAM_ID[seg[0].toUpperCase()]
      } },
    { to: `/${teamTricode}/shooting`, label: 'Scatterplots', match: (p) => {
        const seg = p.split('/').filter(Boolean)
        return seg.length === 2 && advancedPaths.has(seg[1]) && TRICODE_TO_TEAM_ID[seg[0].toUpperCase()]
      } },
    { to: '/leaders',  label: 'Leaders',     match: (p) => p === '/leaders' },
  ]
  const isActive = items.some((it) => it.match(location.pathname))

  // Close on outside click and on Escape. Register listeners only while open
  // to keep the global listener count minimal.
  useEffect(() => {
    if (!open) return
    function onDown(e) {
      if (!containerRef.current) return
      if (containerRef.current.contains(e.target)) return
      // The portaled menu lives outside containerRef — treat clicks inside
      // it as "inside" too so menu-item taps don't immediately close it.
      if (e.target.closest && e.target.closest('.more-tab-menu')) return
      setOpen(false)
    }
    function onKey(e) {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('pointerdown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  function selectItem(to) {
    setOpen(false)
    navigate(to)
  }

  // Button position in viewport coordinates, measured on open so the menu
  // can be rendered with position: fixed. This lets the menu escape the
  // horizontally-scrolling .tabs container on mobile (which was clipping it
  // via overflow-x: auto — the menu rendered but was invisible off-canvas).
  const buttonRef = useRef(null)
  const [menuPos, setMenuPos] = useState(null)
  useEffect(() => {
    if (!open || !buttonRef.current) { setMenuPos(null); return }
    const r = buttonRef.current.getBoundingClientRect()
    // Anchor the menu's right edge to the button's right edge, just below it,
    // then clamp so it stays on-screen on narrow viewports.
    setMenuPos({ top: Math.round(r.bottom + 4), right: Math.round(clampMenuRight(window.innerWidth - r.right)) })
  }, [open])

  return (
    <div className="more-tab-wrap" ref={containerRef} {...hoverHandlers}>
      <button
        ref={buttonRef}
        type="button"
        className={`tab more-tab-button ${isActive ? 'active' : ''}`}
        onPointerDown={(e) => { e.stopPropagation(); setOpen((v) => !v) }}
        aria-haspopup="menu"
        aria-expanded={open}
      >
        More
        <span className="more-tab-caret" aria-hidden="true">{open ? '▴' : '▾'}</span>
      </button>
      {open && menuPos && createPortal(
        <div
          className="more-tab-menu"
          role="menu"
          style={{ position: 'fixed', top: `${menuPos.top}px`, right: `${menuPos.right}px`, zIndex: 9999 }}
          {...hoverHandlers}
        >
          {items.map((it) => (
            <button
              key={it.to}
              type="button"
              role="menuitem"
              className={`more-tab-item ${it.match(location.pathname) ? 'active' : ''}`}
              onPointerDown={(e) => { e.stopPropagation(); selectItem(it.to) }}
            >
              {it.label}
            </button>
          ))}
        </div>,
        document.body
      )}
    </div>
  )
}
