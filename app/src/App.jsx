import { useEffect, useLayoutEffect, useState, useRef } from 'react'
import { Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { createPortal } from 'react-dom'
import PlayerStatsPage from './pages/PlayerStatsPage'
import TeamPicker from './components/TeamPicker'
import StandingsPage from './pages/StandingsPage'
import PlayerProfilePage from './pages/PlayerProfilePage'
import TeamHomePage from './pages/TeamHomePage'
import LeadersPage from './pages/LeadersPage'
import TrendsPage from './pages/TrendsPage'
import LineupsPage from './pages/LineupsPage'
import Footer from './components/Footer'
import BoxScorePage from './pages/BoxScorePage'
import ShootingPage from './pages/advanced/ShootingPage'
import DefensePage from './pages/advanced/DefensePage'
import PlaymakingPage from './pages/advanced/PlaymakingPage'
import HustlePage from './pages/advanced/HustlePage'
import ComparePage from './pages/ComparePage'
import CareerPage from './pages/CareerPage'
import HomePage from './pages/HomePage'
import InsightsPage from './pages/InsightsPage'
import { Analytics } from '@vercel/analytics/react'

const HAWKS_TEAM_ID = 1610612737

// Seasons the dashboard knows about. Auto-computed from today's date
// — July 1 flip, matching the pipeline's SEASON cutover. Oldest season
// in the list is 2025-26 (the first season this site covered); newest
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
  for (let y = current; y >= 2025; y--) list.push(fmt(y))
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
  const [gameLogs, setGameLogs] = useState(null)
  const [lineups5, setLineups5] = useState(null)
  const [lineups4, setLineups4] = useState(null)
  const [lineups3, setLineups3] = useState(null)
  const [lineups2, setLineups2] = useState(null)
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
    setGameLogs(null)
    setLineups5(null)
    setLineups4(null)
    setLineups3(null)
    setLineups2(null)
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
      // Lineups files — optional, one per group size (2/3/4/5-man).
      // Lineups page handles null gracefully per section.
      fetch(`/lineups/${season}/latest-5man.json`).then((r) => (r.ok ? r.json() : null)).catch(() => null),
      fetch(`/lineups/${season}/latest-4man.json`).then((r) => (r.ok ? r.json() : null)).catch(() => null),
      fetch(`/lineups/${season}/latest-3man.json`).then((r) => (r.ok ? r.json() : null)).catch(() => null),
      fetch(`/lineups/${season}/latest-2man.json`).then((r) => (r.ok ? r.json() : null)).catch(() => null),
      // On/off splits — optional
      fetch(`/lineups/${season}/latest-onoff.json`)
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
    ])
      .then(([players, teams, standings, baseline, lboards, logs, l5, l4, l3, l2, oo]) => {
        setPlayerData(players)
        setTeamData(teams)
        setStandingsData(standings)
        setLeagueBaseline(baseline)
        setLeaderboards(lboards)
        setGameLogs(logs)
        setLineups5(l5)
        setLineups4(l4)
        setLineups3(l3)
        setLineups2(l2)
        setOnoff(oo)
      })
      .catch((err) => setError(err.message))
  }, [season])

  const hawks = teamData?.teams.find((t) => t.id === HAWKS_TEAM_ID)
  // Team Stats needs `hawks`, but every other tab works without it, so we
  // keep hawks optional and let HomePage render its own empty state.
  const loaded = season && playerData && teamData && standingsData

  return (
    <main>
      <header>
        <div className="header-actions">
          <TeamPicker />
          <select
            value={season ?? CURRENT_SEASON}
            onChange={(e) => setSeason(e.target.value)}
            className="header-btn header-btn-season"
            aria-label="Select season"
            disabled={!season}
          >
            {SEASONS.map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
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
        <Link to="/" style={{ color: "inherit", textDecoration: "none" }}><h1 className="site-title">Hawks Tracker</h1></Link>
        <p>Atlanta Hawks {playerData?.season ?? season ?? '2025–26'} season dashboard</p>
        {leaderboards?.generated_at && (
          <p className="last-updated">Updated {formatUpdatedAt(leaderboards.generated_at)}</p>
        )}
        <nav className="tabs">
          <NavLink to="/" end className="tab">Team Stats</NavLink>
          <NavLink to="/players" className="tab">Player Stats</NavLink>
          <NavLink to="/lineups" className="tab">Lineups</NavLink>
          <NavLink to="/standings" className="tab">Standings</NavLink>
          <MoreTab />
        </nav>
      </header>
      <section>
        {error && <p>Error: {error}</p>}
        {!error && !loaded && <p>Loading…</p>}
        {loaded && (
          <Routes>
            <Route path="/" element={<HomePage hawks={hawks} teamData={teamData} season={season} />} />
            <Route path="/players" element={<PlayerStatsPage playerData={playerData} />} />
            <Route path="/insights" element={<InsightsPage playerData={playerData} leagueLeaderboards={leaderboards} gameLogs={gameLogs} />} />
            <Route path="/standings" element={<StandingsPage standingsData={standingsData} season={season} />} />
            <Route path="/leaders" element={<LeadersPage leaderboards={leaderboards} playerData={playerData} />} />
            <Route path="/trends" element={<TrendsPage gameLogs={gameLogs} teamData={teamData} onoff={onoff} />} />
            <Route path="/lineups" element={<LineupsPage lineups5={lineups5} lineups4={lineups4} lineups3={lineups3} lineups2={lineups2} onoff={onoff} />} />
            <Route path="/players/:id" element={<PlayerProfilePage playerData={playerData} season={season} leagueBaseline={leagueBaseline} gameLogs={gameLogs} onoff={onoff} />} />
            <Route path="/compare/:ids" element={<ComparePage playerData={playerData} />} />
            <Route path="/career/:playerId" element={<CareerPage playerData={playerData} />} />
            <Route path="/games/:id" element={<BoxScorePage season={season} playerData={playerData} />} />
            <Route path="/teams/:tricode" element={<TeamHomePage teamData={teamData} standingsData={standingsData} season={season} />} />
            <Route path="/shooting"   element={<ShootingPage   playerData={playerData} season={season} />} />
            <Route path="/defense"    element={<DefensePage    playerData={playerData} season={season} />} />
            <Route path="/playmaking" element={<PlaymakingPage playerData={playerData} season={season} />} />
            <Route path="/hustle"     element={<HustlePage     playerData={playerData} season={season} />} />
          </Routes>
        )}
      </section>
      <Footer />
      <Analytics />
    </main>
  )
}

export default App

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
    <select
      className={`tab tab-advanced-dropdown ${isActive ? 'active' : ''}`}
      value={value}
      onChange={(e) => {
        if (e.target.value) navigate(e.target.value)
      }}
    >
      {items.map((item) => (
        <option key={item.value || 'label'} value={item.value}>
          {item.label}
        </option>
      ))}
    </select>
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
  const [open, setOpen] = useState(false)
  const containerRef = useRef(null)

  const items = [
    // Dec 1: Insights moved from top-level nav into More dropdown
    // per Kevin — top row is now Team Stats / Player Stats /
    // Lineups / Standings / More, matching the site's growing nav.
    { to: '/insights', label: 'Insights',    match: (p) => p === '/insights' },
    { to: '/trends',   label: 'Trends',      match: (p) => p === '/trends' },
    { to: '/shooting', label: 'Scatterplots', match: (p) => ['/shooting', '/defense', '/playmaking', '/hustle'].includes(p) },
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
    // Anchor the menu's right edge to the button's right edge, just below it.
    setMenuPos({ top: Math.round(r.bottom + 4), right: Math.round(window.innerWidth - r.right) })
  }, [open])

  return (
    <div className="more-tab-wrap" ref={containerRef}>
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
