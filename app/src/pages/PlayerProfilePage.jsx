import { useEffect, useState } from 'react'
import CustomDropdown from '../components/CustomDropdown.jsx'
import { useParams, Link, useNavigate, useSearchParams } from 'react-router-dom'
import BackLink from '../components/BackLink'
import CompareSelector from '../components/CompareSelector'
import ShotChart from '../components/ShotChart'
import Tabs from '../components/Tabs'
import RapmTab from '../components/RapmTab'
import {
  PlayerTrendRow,
  PLAYER_STATS,
  WINDOW_OPTIONS,
  DEFAULT_WINDOW,
} from './TrendsPage'
import { TRICODE_TO_TEAM_ID } from '../lib/teamIds'

import { ADVANCED_GLOSSARY } from '../lib/advancedGlossary'

export default function PlayerProfilePage({ playerData, season, leagueBaseline, gameLogs, onoff }) {
  const { id } = useParams()
  const [searchParams] = useSearchParams()
  const rawInitialTab = searchParams.get('tab') || undefined
  // Dec 23, 2026: Traditional/Advanced/Hustle now live under a single
  // "Stats" outer tab. If a URL deep-links to one of those sub-views,
  // open the Stats outer tab and remember which inner view to show.
  const STATS_SUB_VIEWS = new Set(['traditional', 'advanced', 'hustle'])
  const initialTab = STATS_SUB_VIEWS.has(rawInitialTab) ? 'stats' : rawInitialTab
  const initialStatsView = STATS_SUB_VIEWS.has(rawInitialTab) ? rawInitialTab : 'traditional' 
  const playerId = Number(id)
  const player = playerData?.players.find((p) => p.id === playerId)

  // Current-player injury status, if any. Fetched from the daily-cron-
  // maintained injuries-<season>.json (NBA official injury report PDF
  // parsed in pipeline/fetch_injury_report.py).
  const [injury, setInjury] = useState(null)
  useEffect(() => {
    if (!player) return
    let cancelled = false
    fetch(`/injuries-${season}.json`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (cancelled || !d) return
        const entry = d.players?.[String(player.id)]
        if (entry) setInjury(entry)
      })
      .catch(() => {}) // Injury file is optional context — never break the page
    return () => { cancelled = true }
  }, [player?.id, season])

  // Full league players list for the Compare picker — so a Hawk's profile
  // can compare against ANY NBA player, not just teammates. Pulled from
  // league_leaderboards.players (id + name + team). Same file the
  // NonHawksProfile and ComparePage lazy-fetch logic use for id lookups.
  // Falls back to playerData.players (Hawks only) until the fetch lands,
  // so the picker is never empty during load.
  const [leaguePlayers, setLeaguePlayers] = useState(null)
  useEffect(() => {
    let cancelled = false
    fetch(`/league_leaderboards-${season}.json`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (cancelled || !d?.players) return
        setLeaguePlayers(d.players)
      })
      .catch(() => {}) // Optional — Hawks fallback keeps picker usable
    return () => { cancelled = true }
  }, [season])

  // Mid-season-trade detector (Dec 17, 2026). A Hawks player who was
  // traded AWAY mid-season (e.g., Trae Young ATL→WAS in 2025-26) still
  // appears in hawksData with only their ATL period of games —
  // misleading when the profile displays "vs. League" and other
  // season-wide stats. Signal: their per-player game log for the season
  // has games on any non-ATL team. When that's true, route them to
  // NonHawksProfile so its cross-team team_player_stats fallback scan
  // picks up their full-season aggregated numbers from whichever team
  // the NBA.com API currently files them with.
  //
  // tradedAway = null while checking (shows loading), true/false after.
  const [tradedAway, setTradedAway] = useState(null)
  useEffect(() => {
    if (!player) { setTradedAway(false); return }  // non-Hawks: skip check
    let cancelled = false
    fetch(`${import.meta.env.BASE_URL}player_game_logs/${player.id}-${season}.json`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (cancelled) return
        if (!d?.games) { setTradedAway(false); return }
        const hasNonATL = d.games.some((g) => g.team_tricode && g.team_tricode !== 'ATL')
        setTradedAway(hasNonATL)
      })
      .catch(() => { if (!cancelled) setTradedAway(false) })
    return () => { cancelled = true }
  }, [player?.id, season])

  // Non-Hawks players: hawksData doesn't contain them, so the find()
  // above returns undefined. Instead of "Player not found", render a
  // pared-down profile with just the Game Logs tab (Phase 5 of #35).
  // NonHawksProfile fetches the per-player game log file itself and
  // 404s gracefully to "Player not found" if we don't have one.
  if (!player) {
    return <NonHawksProfile playerId={playerId} season={season} leagueBaseline={leagueBaseline} />
  }

  // Wait for the trade-away check to resolve before deciding which
  // profile to render. Keeps the UI from flickering HawksProfile →
  // NonHawksProfile on a traded player.
  if (tradedAway === null) {
    return <div className="profile-missing"><p>Loading…</p></div>
  }
  if (tradedAway) {
    return <NonHawksProfile playerId={player.id} season={season} leagueBaseline={leagueBaseline} />
  }

  const headshotUrl = `/nba-headshots/${player.id}.png`

  return (
    <div className="player-profile">
      <BackLink className="profile-back" />

      <header className="profile-header">
        {/* Nov 20: width/height attrs below are the image's INTRINSIC
            dimensions (NBA.com's 1040x760 headshot source), not its
            rendered size. Browsers use them to compute the <img>'s
            aspect ratio before the image loads, so the layout below
            the headshot doesn't shift when the image arrives. The
            rendered size is set by the CSS `width` + `aspect-ratio`
            rules on .profile-headshot. This fix pairs with those CSS
            rules — removing either half brings the reflow back. */}
        <img
          src={headshotUrl}
          alt={player.name}
          className="profile-headshot"
          width="1040"
          height="760"
          onError={(e) => (e.target.style.visibility = 'hidden')}
        />
        <div className="profile-identity">
          <h1>
            {player.name}
            {injury && <InjuryBadge status={injury.status} reason={injury.reason} />}
          </h1>
          <p className="profile-meta">
            {player.pos ?? '—'} · Age {player.age} · Atlanta Hawks
          </p>
          <CompareSelector
            currentPlayerId={player.id}
            options={leaguePlayers || playerData?.players}
            ariaLabel="Compare with another player"
          />
          <Link to={`/career/${player.id}`} className="compare-career-btn">
            Career Comparison →
          </Link>
        </div>
      </header>

      <Tabs
        tabs={[
          {
            key: 'stats',
            label: 'Stats',
            content: <StatsTab
              initialView={initialStatsView}
              traditional={<TraditionalTab player={player} leagueBaseline={leagueBaseline} season={season} />}
              advanced={<AdvancedTab player={player} />}
              hustle={<HustleTab player={player} />}
            />,
          },
          {
            key: 'clutch',
            label: 'Clutch',
            content: <ClutchTab playerId={player.id} season={season} />,
          },
          {
            key: 'shot-charts',
            label: 'Shot Charts',
            content: <ShotChartTab player={player} season={season} leagueBaseline={leagueBaseline} />,
          },
          {
            key: 'game-logs',
            label: 'Game Logs',
            // Phase 2 shell (#35 Dec 1) — Phase 3 fills in the per-player
            // game-log table reading from app/public/player_game_logs/.
            content: <GameLogsTab player={player} season={season} />,
          },
          {
            key: 'tracking',
            label: 'Tracking',
            content: <TrackingTab player={player} />,
          },
          // Trends tab removed Dec 1 (#35 Phase 2) — kept TrendTab function
          // definition below as signpost for possible future restore, matching
          // the Clutch-removal pattern (#27).
          {
            key: 'rapm',
            label: 'RAPM',
            content: <RapmTab players={[player]} singlePlayer={true} />,
          },
        ]}
        initialTab={initialTab}
      />
    </div>
  )
}

/**
 * StatsTab (Dec 23, 2026) — consolidates Traditional / Advanced / Hustle
 * under a single outer "Stats" tab. Reduces player-profile parent tab
 * count from 7 to 5 so the parent-tab row sits above the fold on more
 * viewports. Each sub-view is passed in as a rendered React node, so
 * callers can wire the right props for Hawks vs non-Hawks paths without
 * StatsTab needing to know the difference.
 *
 * initialView: optional prop — when a user deep-links with
 * ?tab=traditional / advanced / hustle, PlayerProfilePage maps that to
 * outer tab 'stats' + initialView = that value. Defaults to 'traditional'.
 */
function StatsTab({ traditional, advanced, hustle, initialView = 'traditional' }) {
  const [view, setView] = useState(initialView)
  const VIEWS = [
    { key: 'traditional', label: 'Traditional', content: traditional },
    { key: 'advanced',    label: 'Advanced',    content: advanced },
    { key: 'hustle',      label: 'Hustle',      content: hustle },
  ]
  return (
    <>
      <div className="stats-tab-toggles">
        {VIEWS.map((v) => (
          <button
            key={v.key}
            type="button"
            className={`stats-tab-toggle ${view === v.key ? 'active' : ''}`}
            onClick={() => setView(v.key)}
          >
            {v.label}
          </button>
        ))}
      </div>
      {VIEWS.find((v) => v.key === view)?.content}
    </>
  )
}

function TraditionalTab({ player, leagueBaseline, season }) {
  return (
    <>
      <section className="profile-stats">
        <h2>{season ? `${season.replace('-', '\u2013')} Season` : 'Season'}</h2>
        <StatLine player={player} />
      </section>

      {player.zones && (
        <section className="profile-zones">
          <h2>Shot Zones</h2>
          <ZoneChips zones={player.zones} />
        </section>
      )}

      <section className="profile-percentiles">
        <h2>vs. League</h2>
        <PercentileBars player={player} />
      </section>
    </>
  )
}

// ─────────────── Hustle + Clutch config ───────────────

// Nov 19: Advanced tab for the player profile. Same 3-section split
// (Overall Efficiency / Shooting / Defense) as the Advanced toggle on
// the Player Stats tab, rendered here as percentile bars so it matches
// the visual style of every other profile tab (Hustle, Clutch, etc.).
// GroupedPctileBars shows a horizontal divider between each sub-array,
// which mirrors the Hawks-red section dividers in the Player Stats table.
const ADVANCED_GROUPS = [
  // Overall Efficiency — 8 stats (4 rows in the 2-column grid)
  [
    { key: 'reb_pct',  label: 'REB%', format: 'pct' },
    { key: 'ast_pct',  label: 'AST%', format: 'pct' },
    { key: 'stl_pct',  label: 'STL%', format: 'pct' },
    { key: 'blk_pct',  label: 'BLK%', format: 'pct' },
    { key: 'tov_pct',  label: 'TOV%', format: 'pct' },
    { key: 'efg_pct',  label: 'eFG%', format: 'pct' },
    { key: 'ts_pct',   label: 'TS%',  format: 'pct' },
    { key: 'fta_rate', label: 'FTr',  format: 'num3' },
  ],
  // Shooting — 2 stats (1 row)
  [
    { key: 'cs_fg3_pct', label: 'C&S 3P%',     format: 'pct' },
    { key: 'pu_fg3_pct', label: 'Pull-Up 3P%', format: 'pct' },
  ],
  // Defense — 2 stats (1 row). Both inverted: lower DFG% Allowed is
  // better, and more-negative DFG+/- vs Norm (shooters doing worse
  // against this player than their season average) is better.
  [
    { key: 'd_fg_pct',    label: 'DFG% Allowed',    format: 'pct',        invert: true },
    { key: 'd_plusminus', label: 'DFG+/- vs Norm',  format: 'pct_signed', invert: true },
  ],
  // Overall Impact — three one-number player ratings. Mirrors the "Overall
  // Impact" section at the end of the Player Stats > Advanced table. All
  // three share the same prorated-MIN pctile pool so the bars mean the
  // same thing across rows: "fraction of qualified players ranked below
  // this one." Numeric scales differ (PER ~15 league avg, FFOS ~50, PIS
  // ~8) but the color + fill depth reads consistently.
  [
    { key: 'per',      label: 'PER',  format: 'num1' },
    { key: 'ffos',     label: 'FFOS', format: 'num1' },
    { key: 'pis',      label: 'PIS',  format: 'num1' },
    { key: 'twi_plus', label: 'TWI+', format: 'num1' },
  ],
]

function AdvancedTab({ player }) {
  // Advanced stats live in three different shapes on the player object:
  //   - flat on root with a sibling _pctile key (reb_pct, ast_pct, ...)
  //   - nested under shooting_tracking.<split>.<stat>.{value, pctile}
  //   - nested under defense_tracking.<stat>.{value, pctile}
  // Normalize all of them to the {value, pctile} shape that
  // GroupedPctileBars reads via data[key].
  const advData = {
    reb_pct:   { value: player.reb_pct,   pctile: player.reb_pct_pctile },
    ast_pct:   { value: player.ast_pct,   pctile: player.ast_pct_pctile },
    stl_pct:   { value: player.stl_pct,   pctile: player.stl_pct_pctile },
    blk_pct:   { value: player.blk_pct,   pctile: player.blk_pct_pctile },
    tov_pct:   { value: player.tov_pct,   pctile: player.tov_pct_pctile },
    efg_pct:   { value: player.efg_pct,   pctile: player.efg_pct_pctile },
    ts_pct:    { value: player.ts_pct,    pctile: player.ts_pct_pctile },
    fta_rate:  { value: player.fta_rate,  pctile: player.fta_rate_pctile },
    per:       { value: player.per,       pctile: player.per_pctile },
    ffos:      { value: player.ffos,      pctile: player.ffos_pctile },
    pis:       { value: player.pis,       pctile: player.pis_pctile },
    twi_plus:  { value: player.twi_plus,  pctile: player.twi_plus_pctile },
    cs_fg3_pct: {
      value:  player.shooting_tracking?.cs?.fg3_pct?.value,
      pctile: player.shooting_tracking?.cs?.fg3_pct?.pctile,
    },
    pu_fg3_pct: {
      value:  player.shooting_tracking?.pullup?.fg3_pct?.value,
      pctile: player.shooting_tracking?.pullup?.fg3_pct?.pctile,
    },
    d_fg_pct: {
      value:  player.defense_tracking?.d_fg_pct?.value,
      pctile: player.defense_tracking?.d_fg_pct?.pctile,
    },
    d_plusminus: {
      value:  player.defense_tracking?.pct_plusminus?.value,
      pctile: player.defense_tracking?.pct_plusminus?.pctile,
    },
  }

  // Early-season or bench-end player with no advanced data at all — the
  // nested tracking blocks are absent AND the flat ratios haven't been
  // computed. Show a placeholder matching the HustleTab empty state.
  const hasAny =
    player.ts_pct != null ||
    player.shooting_tracking != null ||
    player.defense_tracking != null
  if (!hasAny) {
    return (
      <div className="tab-placeholder">
        <p>No advanced stats available yet.</p>
      </div>
    )
  }

  return (
    <section className="profile-percentiles">
      <GroupedPctileBars groups={ADVANCED_GROUPS} data={advData} />
      {/* Nov 24: glossary (Option A, Kevin). Mirrors the glossary under the
          Player Stats > Advanced table. Entries shared via
          app/src/lib/advancedGlossary.js so both views stay in sync. Inherits
          the 600px cap on .profile-percentiles so the collapsed/expanded
          glossary matches the bar column width above. */}
      <details className="boxscore-glossary">
        <summary className="boxscore-glossary-summary">
          Glossary — what do these stats mean?
        </summary>
        <dl className="boxscore-glossary-list">
          {ADVANCED_GLOSSARY.map((e) => (
            <div key={e.label} className="boxscore-glossary-item">
              <dt className="boxscore-glossary-term">{e.label}</dt>
              <dd className="boxscore-glossary-def">{e.def}</dd>
              {e.formula && (
                <dd className="boxscore-glossary-formula">
                  <span className="boxscore-glossary-formula-label">Formula:</span>{' '}
                  {e.formula}
                </dd>
              )}
            </div>
          ))}
        </dl>
      </details>
    </section>
  )
}

const HUSTLE_GROUPS = [
  [
    { key: 'contested_shots', label: 'Contested Shots', format: 'num1' },
    { key: 'box_outs', label: 'Box Outs', format: 'num1' },
    { key: 'contested_shots_2pt', label: 'Contested 2PT', format: 'num1' },
    { key: 'pct_box_outs_off', label: 'Off. Box Outs', format: 'pct' },
    { key: 'contested_shots_3pt', label: 'Contested 3PT', format: 'num1' },
    { key: 'pct_box_outs_def', label: 'Def. Box Outs', format: 'pct' },
    { key: 'screen_assists', label: 'Screen Assists', format: 'num1' },
    { key: 'charges_drawn', label: 'Charges Drawn', format: 'num1' },
    { key: 'screen_ast_pts', label: 'Screen Assist PTS', format: 'num1' },
    { key: 'deflections', label: 'Deflections', format: 'num1' },
    { key: 'loose_balls_recovered', label: 'Loose Balls Recovered', format: 'num1' },
  ],
]

function formatStatValue(value, format) {
  if (value == null || Number.isNaN(value)) return '—'
  if (format === 'pct') return `${(value * 100).toFixed(1)}%`
  if (format === 'pct_raw') return `${Number(value).toFixed(1)}%`
  // Nov 19: added for the Advanced tab — DFG+/- vs Norm is a signed
  // percentage that reads better with an explicit "+" on positives,
  // and FTr (free-throw rate) is customarily shown to 3 decimals.
  if (format === 'pct_signed') {
    const n = value * 100
    return `${n > 0 ? '+' : ''}${n.toFixed(1)}%`
  }
  if (format === 'num3') return Number(value).toFixed(3)
  if (format === 'int') return `${Math.round(value)}`
  return Number(value).toFixed(1)
}

function GroupedPctileBars({ groups, data }) {
  return (
    <div className="pctile-grouped">
      {groups.map((group, gIdx) => (
        <div key={gIdx}>
          {gIdx > 0 && <div className="pctile-divider" />}
          <div className="pctile-group">
            {group.map((field, i) => {
              // Allow {placeholder: true} entries to render an empty grid cell
              // so authors can control pairing in the 2-column layout (used by
              // the Shooting sub-blocks to put FGA/3PA on the left column and
              // FG%/3P%/eFG% on the right).
              if (field.placeholder) {
                return <div key={`ph-${i}`} className="pctile-placeholder" aria-hidden="true" />
              }
              const { key, label, format, invert } = field
              const entry = data?.[key]
              return (
                <PctileBar
                  key={key}
                  label={label}
                  value={formatStatValue(entry?.value, format)}
                  pctile={entry?.pctile}
                  invert={invert}
                />
              )
            })}
          </div>
        </div>
      ))}
    </div>
  )
}

function HustleTab({ player }) {
  if (!player.hustle) {
    return (
      <div className="tab-placeholder">
        <p>No hustle data available yet.</p>
      </div>
    )
  }
  return (
    <section className="profile-percentiles">
      <GroupedPctileBars groups={HUSTLE_GROUPS} data={player.hustle} />
    </section>
  )
}

// Tracks whether the viewport matches the mobile media query so components can
// swap stat orderings between the desktop two-column read-down ordering and a
// mobile straight-down ordering. Listens for changes so a desktop user resizing
// their window flips live.
function useIsMobile() {
  const [isMobile, setIsMobile] = useState(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return false
    return window.matchMedia('(max-width: 640px)').matches
  })
  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return
    const mq = window.matchMedia('(max-width: 640px)')
    const handler = (e) => setIsMobile(e.matches)
    mq.addEventListener('change', handler)
    return () => mq.removeEventListener('change', handler)
  }, [])
  return isMobile
}

// Shot Charts tab — single player only.
//
// Dec 16 2026 (Kevin's ask): the in-tab "+ Compare with…" picker
// (Dec 1 ship) was removed. It was Hawks-only and inconsistent with
// non-Hawks profiles, which never had it. The Compare page's
// dedicated Shot Charts tab (shipped Dec 15 PM in commits 26c64ff7
// + f4fce62a) now serves the multi-player shot comparison use case
// league-wide, so the on-profile version was redundant.
//
// Removed from this file in the same change: the SHOT_COMPARE_MAX
// constant, the compare-chip header, the shared view toggle, the
// compare grid rendering, and the ShotCompareAddPicker component.
// If on-profile compare is ever wanted back, the pattern lives in
/**
 * ClutchTab (Dec 24, 2026) — Phase 2 ship 1 UI surface for the PBP clutch
 * analytics landed as commit e65a1619. Fetches per_player_clutch-<SEASON>.json
 * on mount (244KB, lazy — only paid when user clicks the tab) and renders
 * this player's clutch line plus season-totals + per-game table.
 *
 * Clutch definition: NBA standard — last 5:00 of Q4 or OT with |margin| <= 5.
 * MIN is approximate (~seconds off per clutch stretch, see
 * pipeline/transform_pbp_clutch.py docstring for details). Exact MIN
 * requires full 5-man lineup state reconstruction, deferred to a later ship.
 */
function ClutchTab({ playerId, season }) {
  const [state, setState] = useState({ loading: true, data: null, error: null })

  useEffect(() => {
    let cancelled = false
    setState({ loading: true, data: null, error: null })
    fetch(`/per_player_clutch-${season}.json`)
      .then(async (r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        const text = await r.text()
        try { return JSON.parse(text) } catch { throw new Error('NOT_AVAILABLE') }
      })
      .then((d) => {
        if (cancelled) return
        setState({ loading: false, data: d, error: null })
      })
      .catch((e) => {
        if (cancelled) return
        setState({ loading: false, data: null, error: e.message })
      })
    return () => { cancelled = true }
  }, [playerId, season])

  if (state.loading) return <p className="muted">Loading clutch stats…</p>
  if (state.error === 'NOT_AVAILABLE') return <p className="muted">Clutch stats for the {season} season aren't available yet.</p>
  if (state.error) return <p className="muted">Could not load clutch stats: {state.error}</p>

  const p = state.data.players[String(playerId)]
  if (!p || p.clutch_games === 0) {
    return <p className="muted">No clutch minutes for this player this season.</p>
  }

  // Display helpers — match the formatting conventions used elsewhere on the profile.
  const num1 = (v) => (v == null ? '—' : Number(v).toFixed(1))
  const pct  = (v) => (v == null ? '—' : (v * 100).toFixed(1) + '%')
  const signed = (v) => (v == null ? '—' : (v > 0 ? '+' : '') + v)
  const perGame = (total, games) => (games > 0 ? (total / games).toFixed(1) : '—')

  const gp = p.clutch_games

  return (
    <section className="profile-clutch">
      <h2>Clutch</h2>
      <div className="stat-line">
        <span className="stat-line-item">
          <span className="stat-line-value">{gp}</span>
          {' '}
          <span className="stat-line-label">clutch games</span>
        </span>
        <span className="stat-line-item">
          <span className="stat-line-sep" aria-hidden="true"> · </span>
          <span className="stat-line-value">{num1(p.clutch_min)}</span>
          {' '}
          <span className="stat-line-label">clutch MIN</span>
        </span>
        <span className="stat-line-item">
          <span className="stat-line-sep" aria-hidden="true"> · </span>
          <span className="stat-line-value">{signed(p.plus_minus)}</span>
          {' '}
          <span className="stat-line-label">+/-</span>
        </span>
      </div>

      <div className="profile-clutch-table-wrap">
        <table className="player-stats player-stats-clutch">
          <thead>
            <tr>
              <th>Stat</th>
              <th>Per Game</th>
            </tr>
          </thead>
          <tbody>
            <tr><td>MIN</td><td>{perGame(p.clutch_min, gp)}</td></tr>
            <tr><td>PTS</td><td>{perGame(p.pts, gp)}</td></tr>
            <tr><td>REB</td><td>{perGame(p.reb, gp)}</td></tr>
            <tr><td>AST</td><td>{perGame(p.ast, gp)}</td></tr>
            <tr><td>STL</td><td>{perGame(p.stl, gp)}</td></tr>
            <tr><td>BLK</td><td>{perGame(p.blk, gp)}</td></tr>
            <tr><td>TOV</td><td>{perGame(p.tov, gp)}</td></tr>
            <tr><td>FGM / FGA</td><td>{perGame(p.fgm, gp)} / {perGame(p.fga, gp)}</td></tr>
            <tr><td>3PM / 3PA</td><td>{perGame(p.fg3m, gp)} / {perGame(p.fg3a, gp)}</td></tr>
            <tr><td>FTM / FTA</td><td>{perGame(p.ftm, gp)} / {perGame(p.fta, gp)}</td></tr>
          </tbody>
        </table>
      </div>

      <h3 className="profile-clutch-rates-heading">Shooting Efficiency</h3>
      <div className="profile-clutch-table-wrap">
        <table className="player-stats player-stats-clutch">
          <thead>
            <tr>
              <th>Stat</th>
              <th>Per Game</th>
            </tr>
          </thead>
          <tbody>
            <tr><td>FG%</td><td>{pct(p.fg_pct)}</td></tr>
            <tr><td>3P%</td><td>{pct(p.fg3_pct)}</td></tr>
            <tr><td>FT%</td><td>{pct(p.ft_pct)}</td></tr>
            <tr><td>eFG%</td><td>{pct(p.efg_pct)}</td></tr>
            <tr><td>TS%</td><td>{pct(p.ts_pct)}</td></tr>
          </tbody>
        </table>
      </div>

      <p className="profile-clutch-footer muted">
        Clutch = last 5:00 of Q4 or OT with margin within 5 points (NBA standard).
        Clutch MIN is approximate — see <code>pipeline/transform_pbp_clutch.py</code> for the derivation.
      </p>
    </section>
  )
}

// git history (see commit this change belongs to) and CompareShotCharts
// in ComparePage.jsx is a direct template.
function ShotChartTab({ player, season, leagueBaseline }) {
  return (
    <section className="profile-shots">
      <h2>Shot Chart</h2>
      <ShotChart
        playerId={player.id}
        season={season}
        leagueBaseline={leagueBaseline}
        zones={player.zones}
      />
    </section>
  )
}

function ComingSoon({ label }) {
  return (
    <div className="tab-placeholder">
      <p>{label} coming soon.</p>
    </div>
  )
}

// ─────────────── Tracking tab config ───────────────
// Mirrors the Advanced pages' structure (Shooting splits, Defense tracking,
// Playmaking sub-blocks). Each sub-block's fields are read from the matching
// block on the Hawks player (player.shooting_tracking.<sub>,
// player.defense_tracking, player.playmaking_tracking.<sub>) which Phase 1
// enriched into hawksData. Values are stored as {value, pctile} and consumed
// by GroupedPctileBars.

const SHOOTING_SUBBLOCKS = [
  { key: 'cs',          label: 'Catch & Shoot' },
  { key: 'pullup',      label: 'Pull-Up' },
  { key: 'contested',   label: 'Contested' },
  { key: 'uncontested', label: 'Uncontested' },
]

const SHOOTING_FIELDS = [
  // Grid is row-first with 2 columns, so we pair volume with efficiency per
  // row: FGA|FG%, 3PA|3P%, (empty)|eFG%. FGM/3PM were dropped because the
  // attempt + percentage columns already carry the "how often made" story.
  { key: 'fga',     label: 'FGA',  format: 'num1' },
  { key: 'fg_pct',  label: 'FG%',  format: 'pct'  },
  { key: 'fg3a',    label: '3PA',  format: 'num1' },
  { key: 'fg3_pct', label: '3P%',  format: 'pct'  },
  { placeholder: true },
  { key: 'efg_pct', label: 'eFG%', format: 'pct'  },
]

const DEFENSE_FIELDS = [
  // DFGM dropped — DFGA + DFG% already carry the "how often made against" story.
  { key: 'd_fga',          label: 'DFGA',           format: 'num1'                },
  { key: 'd_fg_pct',       label: 'DFG%',           format: 'pct',  invert: true  },
  { key: 'normal_fg_pct',  label: 'Normal FG%',     format: 'pct'                 },
  { key: 'pct_plusminus',  label: 'DFG± vs Norm',   format: 'pct',  invert: true  },
]

const PLAYMAKING_SUBBLOCKS = [
  { key: 'drives',      label: 'Drives' },
  { key: 'passing',     label: 'Passing' },
  { key: 'possessions', label: 'Touches' },
]

const PLAYMAKING_FIELDS = {
  drives: [
    // Drive FGM dropped — Drive FGA + Drive FG% carry the same info without duplication.
    { key: 'drives',        label: 'Drives',        format: 'num1' },
    { key: 'drive_fga',     label: 'Drive FGA',     format: 'num1' },
    { key: 'drive_fg_pct',  label: 'Drive FG%',     format: 'pct'  },
    { key: 'drive_pts',     label: 'Drive PTS',     format: 'num1' },
    { key: 'drive_ast',     label: 'Drive AST',     format: 'num1' },
    { key: 'drive_tov',     label: 'Drive TOV',     format: 'num1', invert: true },
  ],
  passing: [
    { key: 'passes_made',         label: 'Passes Made',          format: 'num1' },
    { key: 'passes_received',     label: 'Passes Received',      format: 'num1' },
    { key: 'potential_ast',       label: 'Potential AST',        format: 'num1' },
    { key: 'ast_points_created',  label: 'AST Points Created',   format: 'num1' },
    { key: 'ast_to_pass_pct',     label: 'AST / Pass %',         format: 'pct'  },
  ],
  possessions: [
    { key: 'touches',            label: 'Touches',            format: 'num1' },
    { key: 'front_ct_touches',   label: 'Front Ct Touches',   format: 'num1' },
    { key: 'time_of_poss',       label: 'Time of Poss.',      format: 'num1' },
    { key: 'avg_sec_per_touch',  label: 'Avg Sec / Touch',    format: 'num1' },
    { key: 'pts_per_touch',      label: 'Pts per Touch',      format: 'num1' },
    { key: 'elbow_touches',      label: 'Elbow Touches',      format: 'num1' },
    { key: 'post_touches',       label: 'Post Touches',       format: 'num1' },
    { key: 'paint_touches',      label: 'Paint Touches',      format: 'num1' },
  ],
}

function TrackingTab({ player }) {
  const hasShooting   = !!player.shooting_tracking
  const hasDefense    = !!player.defense_tracking
  const hasPlaymaking = !!player.playmaking_tracking

  // Pick first available category by default; falls back to Shooting if none
  // (component will show an empty state).
  const firstCategory = hasShooting ? 'shooting' : hasDefense ? 'defense' : hasPlaymaking ? 'playmaking' : 'shooting'
  const [category, setCategory] = useState(firstCategory)
  const [shootingSub, setShootingSub] = useState(SHOOTING_SUBBLOCKS[0].key)
  const [playmakingSub, setPlaymakingSub] = useState(PLAYMAKING_SUBBLOCKS[0].key)

  if (!hasShooting && !hasDefense && !hasPlaymaking) {
    return (
      <div className="tab-placeholder">
        <p>No tracking data available yet.</p>
      </div>
    )
  }

  return (
    <section className="profile-percentiles profile-tracking">
      <div className="tracking-toggle-row">
        <button
          type="button"
          className={`tracking-toggle-btn ${category === 'shooting' ? 'active' : ''}`}
          onClick={() => setCategory('shooting')}
          disabled={!hasShooting}
        >
          Shooting
        </button>
        <button
          type="button"
          className={`tracking-toggle-btn ${category === 'defense' ? 'active' : ''}`}
          onClick={() => setCategory('defense')}
          disabled={!hasDefense}
        >
          Defense
        </button>
        <button
          type="button"
          className={`tracking-toggle-btn ${category === 'playmaking' ? 'active' : ''}`}
          onClick={() => setCategory('playmaking')}
          disabled={!hasPlaymaking}
        >
          Playmaking
        </button>
      </div>

      {category === 'shooting' && (
        <>
          <div className="tracking-subtoggle-row">
            {SHOOTING_SUBBLOCKS.map(sb => (
              <button
                key={sb.key}
                type="button"
                className={`tracking-subtoggle-btn ${shootingSub === sb.key ? 'active' : ''}`}
                onClick={() => setShootingSub(sb.key)}
              >
                {sb.label}
              </button>
            ))}
          </div>
          <GroupedPctileBars
            groups={[SHOOTING_FIELDS]}
            data={player.shooting_tracking?.[shootingSub]}
          />
        </>
      )}

      {category === 'defense' && (
        <GroupedPctileBars
          groups={[DEFENSE_FIELDS]}
          data={player.defense_tracking}
        />
      )}

      {category === 'playmaking' && (
        <>
          <div className="tracking-subtoggle-row">
            {PLAYMAKING_SUBBLOCKS.map(sb => (
              <button
                key={sb.key}
                type="button"
                className={`tracking-subtoggle-btn ${playmakingSub === sb.key ? 'active' : ''}`}
                onClick={() => setPlaymakingSub(sb.key)}
              >
                {sb.label}
              </button>
            ))}
          </div>
          <GroupedPctileBars
            groups={[PLAYMAKING_FIELDS[playmakingSub]]}
            data={player.playmaking_tracking?.[playmakingSub]}
          />
        </>
      )}
    </section>
  )
}

function StatLine({ player }) {
  // Dec 23, 2026: redesigned from red-pill chips to a single inline text
  // line with dot separators. Reads like a byline — "21 GP · 33.1 MPG" —
  // keeps the Hawks-red accent reserved for actual data moments
  // (percentile fills, active toggles) rather than UI chrome.
  const rows = [
    ['GP', player.gp],
    ['MPG', fmt(player.mpg)],
  ]
  return (
    <div className="stat-line">
      {rows.map(([label, value], i) => (
        <span className="stat-line-item" key={label}>
          {i > 0 && <span className="stat-line-sep" aria-hidden="true"> · </span>}
          <span className="stat-line-value">{value}</span>
          {' '}
          <span className="stat-line-label">{label}</span>
        </span>
      ))}
    </div>
  )
}

function ZoneChips({ zones }) {
  // Now renders as PctileBar rows (same style as the vs. League section
  // below) so every zone shows label + gradient-colored bar + dot with
  // percentile + value. Uses zone.pctile from the pipeline; invert=false
  // for all zones since higher FG% is always better.
  // Nov 19: added shortLabel per row — PctileBar shows the full label on
  // desktop and the short label on mobile (≤640px). The Shot Zones column
  // was previously too narrow on phones, cutting "Mid-Range" to "Mid-..."
  // and "Above Break" to "Abov...".
  const rows = [
    ['At Rim',       'Rim',   zones.at_rim],
    ['Paint',        'Paint', zones.paint],
    ['Mid-Range',    'Mid',   zones.mid],
    ['Corner 3',     'C3',    zones.corner_3],
    ['Above Break',  'ATB 3', zones.above_break_3],
  ]
  return (
    <div className="pctile-bars">
      {rows.map(([label, shortLabel, z]) => {
        const value = z.pct == null ? '—' : (z.pct * 100).toFixed(1) + '%'
        return (
          <PctileBar
            key={label}
            label={label}
            shortLabel={shortLabel}
            pctile={z.pctile ?? null}
            invert={false}
            value={value}
          />
        )
      })}
    </div>
  )
}

function PercentileBars({ player }) {
  // [label, pctile, invert, rawValue]
  const rows = [
    ['PPG',  player.ppg_pctile,     false, fmt(player.ppg)],
    ['RPG',  player.rpg_pctile,     false, fmt(player.rpg)],
    ['APG',  player.apg_pctile,     false, fmt(player.apg)],
    ['SPG',  player.spg_pctile,     false, fmt(player.spg)],
    ['BPG',  player.bpg_pctile,     false, fmt(player.bpg)],
    ['TOV',  player.tov_pctile,     false, fmt(player.tov)],
    ['FG%',  player.fg_pct_pctile,  false, pct(player.fg_pct)],
    ['3P%',  player.fg3_pct_pctile, false, pct(player.fg3_pct)],
    ['FT%',  player.ft_pct_pctile,  false, pct(player.ft_pct)],
    ['eFG%', player.efg_pct_pctile, false, pct(player.efg_pct)],
    ['TS%',  player.ts_pct_pctile,  false, pct(player.ts_pct)],
  ]
  return (
    <div className="pctile-bars">
      {rows.map(([label, pctile, invert, value]) => (
        <PctileBar key={label} label={label} pctile={pctile} invert={invert} value={value} />
      ))}
    </div>
  )
}

function PctileBar({ label, shortLabel, pctile, invert, value }) {
  const colorPctile = invert && pctile != null ? 1 - pctile : pctile
  const bg = colorForPctile(colorPctile)
  const widthPct = pctile == null ? 0 : (colorPctile ?? 0) * 100
  const dotLabel = pctile == null ? '—' : Math.round((invert ? 1 - pctile : pctile) * 100)

  return (
    <div className="pctile-bar-row">
      <div className="pctile-bar-label">
        {shortLabel ? (
          <>
            {/* Nov 19: two spans + CSS toggle (see .pctile-bar-label-full /
                -short in index.css). Full label shows on desktop, short on
                mobile ≤640px. No JS media query — pure CSS swap. */}
            <span className="pctile-bar-label-full">{label}</span>
            <span className="pctile-bar-label-short">{shortLabel}</span>
          </>
        ) : (
          label
        )}
      </div>
      <div className="pctile-bar-track">
        <div
          className="pctile-bar-fill"
          style={{ width: `${widthPct}%`, backgroundColor: bg }}
        />
        {pctile != null && (
          <div
            className="pctile-bar-dot"
            style={{ left: `${widthPct}%`, backgroundColor: bg }}
          >
            {dotLabel}
          </div>
        )}
      </div>
      <div className="pctile-bar-value">{value}</div>
    </div>
  )
}

function colorForPctile(pctile) {
  if (pctile == null) return 'transparent'
  const BLUE = [63, 81, 181]
  const MID  = [138, 130, 144]
  const RED  = [200, 16, 46]
  const [r1, g1, b1] = pctile <= 0.5 ? BLUE : MID
  const [r2, g2, b2] = pctile <= 0.5 ? MID  : RED
  const t = pctile <= 0.5 ? pctile * 2 : (pctile - 0.5) * 2
  const r = Math.round(r1 + (r2 - r1) * t)
  const g = Math.round(g1 + (g2 - g1) * t)
  const b = Math.round(b1 + (b2 - b1) * t)
  return `rgb(${r}, ${g}, ${b})`
}

function fmt(value) {
  if (value == null) return '—'
  return value.toFixed(1)
}

function pct(value) {
  if (value == null) return '—'
  return (value * 100).toFixed(1) + '%'
}



/**
 * Trend tab — shows this player's row from the Trends page (their 12 stat
 * sparklines + Season/Last-N pairs + delta pills). Adds a rolling-window
 * picker so the user can switch between Last 5/10/15/20 for just this
 * player without leaving the profile. Reuses PlayerTrendRow/PLAYER_STATS
 * from the main Trends page so the two views can't drift.
 */
// NonHawksProfile — league-wide player profile for non-Hawks players.
// Shows name, position, current team, headshot, injury badge, and 5 tabs:
//   Game Logs / Hustle / Shot Charts / Tracking / RAPM
// Career Comparison link still deferred — requires per-player career files
// for the full league (currently transform_player_career.py is Hawks-only).
// Back link uses browser history rather than /players so the user returns
// to where they came from (typically a box score where they clicked the
// name). Added Dec 1 as Phase 5 of #35; expanded to 3 tabs Dec 6 (Option A
// #39); expanded to 5 tabs Dec 6 PM (Option C Phase 1 #39).
function NonHawksProfile({ playerId, season, leagueBaseline }) {
  const navigate = useNavigate()
  const [roster, setRoster] = useState({ status: 'loading', entry: null, team: null })
  const [gameLog, setGameLog] = useState({ status: 'loading', data: null })
  const [injury, setInjury] = useState(null)
  // RAPM + zones data (Option A — Dec 6, 2026). Used by the RAPM and
  // Shot Charts tabs. All three fetches degrade gracefully when the
  // underlying files are missing (past seasons lack the 3yr RAPM file;
  // some players may not be in league_leaderboards; etc.).
  const [rapm1yr, setRapm1yr] = useState(null)
  const [rapm3yr, setRapm3yr] = useState(null)
  const [rapmHistory, setRapmHistory] = useState(null)
  const [zones, setZones] = useState(null)
  // Hustle + 3 tracking blocks (Option C Phase 1 — Dec 6, 2026). Fed to
  // HustleTab and TrackingTab, same components HawksProfile uses. Hustle
  // lives on league_leaderboards (pulled in the zones useEffect below);
  // the 3 tracking blocks live in per-team files keyed by team_id.
  const [hustle, setHustle] = useState(null)
  const [shootingTracking, setShootingTracking] = useState(null)
  const [defenseTracking, setDefenseTracking] = useState(null)
  const [playmakingTracking, setPlaymakingTracking] = useState(null)
  // All league players with id + name — fuels the CompareSelector dropdown.
  // Sourced from league_leaderboards.players, same file the zones useEffect
  // reads below for this player's zone block. Added Dec 15, 2026.
  const [leaguePlayers, setLeaguePlayers] = useState(null)
  // Per-team stats block (Traditional + Advanced tabs — Dec 6 PM 2026).
  // Holds the single team_player_stats row for this player, which carries
  // all the counting/pct stats + their pctiles that TraditionalTab's
  // StatLine/PercentileBars and AdvancedTab's GroupedPctileBars read.
  const [playerStats, setPlayerStats] = useState(null)

  // Fetch per-player game log file first — if it 404s, the player isn't
  // one we have data for and we show the "Player not found" fallback.
  useEffect(() => {
    let cancelled = false
    const url = `${import.meta.env.BASE_URL}player_game_logs/${playerId}-${season}.json`
    fetch(url)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (!cancelled) setGameLog({ status: d ? 'ok' : 'none', data: d }) })
      .catch(() => { if (!cancelled) setGameLog({ status: 'none', data: null }) })
    return () => { cancelled = true }
  }, [playerId, season])

  // Fetch team_rosters to look up player's position + team name. Falls
  // back to game-log's team_tricode_latest if the roster lookup misses
  // (player not in current roster — maybe traded away, waived, G-League).
  useEffect(() => {
    let cancelled = false
    fetch(`${import.meta.env.BASE_URL}team_rosters-${season}.json`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (cancelled || !d) return
        // Walk every team to find this player (teams keyed by team_id).
        // Attach team_id to the team object — the key is the id, and
        // downstream useEffects (tracking, hustle) need it for per-team
        // file fetches like /shooting_tracking/<team_id>-<season>.json.
        for (const [teamIdStr, team] of Object.entries(d.teams || {})) {
          const entry = team.players?.find((p) => p.player_id === playerId)
          if (entry) {
            setRoster({ status: 'ok', entry, team: { ...team, team_id: Number(teamIdStr) } })
            return
          }
        }
        setRoster({ status: 'ok', entry: null, team: null })
      })
      .catch(() => setRoster({ status: 'ok', entry: null, team: null }))
    return () => { cancelled = true }
  }, [playerId, season])

  // Injury badge — same injury file Hawks profiles read, but covers all teams.
  useEffect(() => {
    let cancelled = false
    fetch(`${import.meta.env.BASE_URL}injuries-${season}.json`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (cancelled || !d) return
        const entry = d.players?.[String(playerId)]
        if (entry) setInjury(entry)
      })
      .catch(() => {})
    return () => { cancelled = true }
  }, [playerId, season])

  // RAPM current snapshot (1yr + 3yr) — use the same SPA-fallback-safe
  // JSON-parse pattern we use elsewhere (missing files return the HTML
  // SPA shell with 200 OK, not a real 404, in both Vite dev and Vercel
  // prod). 3yr file only exists for the current season (2026-27) — past
  // seasons get null and RapmTab renders em-dashes.
  useEffect(() => {
    let cancelled = false
    const safeJsonFetch = (url) => fetch(url).then(async (r) => {
      if (!r.ok) return null
      const text = await r.text()
      try { return JSON.parse(text) } catch { return null }
    }).catch(() => null)
    Promise.all([
      safeJsonFetch(`/engelmann_rapm-1yr-${season}.json`),
      safeJsonFetch(`/engelmann_rapm-3yr-${season}.json`),
    ]).then(([f1, f3]) => {
      if (cancelled) return
      const pick = (file) => {
        if (!file?.players) return null
        const entry = file.players.find((p) => p.player_id === playerId)
        if (!entry) return null
        return {
          off:          Math.round(entry.off_rapm * 100) / 100,
          def:          Math.round(entry.def_rapm * 100) / 100,
          total:        Math.round(entry.total_rapm * 100) / 100,
          off_pctile:   entry.off_rapm_pctile,
          def_pctile:   entry.def_rapm_pctile,
          total_pctile: entry.total_rapm_pctile,
          poss:         entry.poss,
        }
      }
      setRapm1yr(pick(f1))
      setRapm3yr(pick(f3))
    })
    return () => { cancelled = true }
  }, [playerId, season])

  // RAPM per-season history — walk every engelmann_rapm-1yr-*.json file we
  // have on disk. For simplicity we hardcode the known season range (same
  // range the pipeline runs for). RapmTab shows the single-line career
  // chart when history is non-empty.
  useEffect(() => {
    let cancelled = false
    const SEASONS = [
      '2013-14','2014-15','2015-16','2016-17','2017-18','2018-19','2019-20',
      '2020-21','2021-22','2022-23','2023-24','2024-25','2025-26','2026-27',
    ]
    const safeJsonFetch = (url) => fetch(url).then(async (r) => {
      if (!r.ok) return null
      const text = await r.text()
      try { return JSON.parse(text) } catch { return null }
    }).catch(() => null)
    Promise.all(SEASONS.map((s) => safeJsonFetch(`/engelmann_rapm-1yr-${s}.json`)))
      .then((files) => {
        if (cancelled) return
        const history = {}
        files.forEach((f, i) => {
          if (!f?.players) return
          const e = f.players.find((p) => p.player_id === playerId)
          if (!e) return
          history[SEASONS[i]] = {
            total:        Math.round(e.total_rapm * 100) / 100,
            total_pctile: e.total_rapm_pctile,
            poss:         e.poss,
          }
        })
        setRapmHistory(Object.keys(history).length ? history : null)
      })
    return () => { cancelled = true }
  }, [playerId])

  // Shot zones for ShotChart — pulled from league_leaderboards (every
  // qualifying player has the zone aggregate with fga/fgm/pct per zone).
  // Note: league_leaderboards.hustle has FLAT values with no pctile; we
  // pull hustle from the per-team /hustle/<teamId>-<season>.json files
  // instead (enriched with {value, pctile} by transform_hustle.py).
  useEffect(() => {
    let cancelled = false
    fetch(`/league_leaderboards-${season}.json`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (cancelled || !d?.players) return
        const entry = d.players.find((p) => p.id === playerId)
        setZones(entry?.zones || null)
        // Also stash the full players array for the compare picker.
        setLeaguePlayers(d.players)
      })
      .catch(() => {})
    return () => { cancelled = true }
  }, [playerId, season])

  // Per-team tracking files (Option C Phase 1). Needs teamId from the
  // roster useEffect above; waits until that resolves. Each file holds
  // the full roster for that team-season with the matching tracking
  // block attached to each player. Missing file / missing player -> null
  // state -> TrackingTab shows its built-in "No X data available" state
  // for that sub-category (shooting / defense / playmaking).
  const teamId = roster.team?.team_id ?? null
  useEffect(() => {
    if (!teamId) return
    let cancelled = false
    const safeJsonFetch = (url) => fetch(url).then(async (r) => {
      if (!r.ok) return null
      const text = await r.text()
      try { return JSON.parse(text) } catch { return null }
    }).catch(() => null)
    const pick = (file, key) => {
      if (!file?.players) return null
      const entry = file.players.find((p) => p.id === playerId)
      return entry?.[key] || null
    }
    // post-launch-followups #47 (hustle commit 1): also fetch per-team
    // hustle splits. For traded players the split carries per-team hustle
    // numbers (5 games for Trae WAS, not 15 combined with ATL). Prefer
    // the split entry over the full-season when present for this player.
    const pickSplit = (file, key) => {
      if (!file?.split_players) return null
      const entry = file.split_players.find((p) => p.id === playerId)
      return entry?.[key] || null
    }
    Promise.all([
      safeJsonFetch(`/shooting_tracking/${teamId}-${season}.json`),
      safeJsonFetch(`/defense_tracking/${teamId}-${season}.json`),
      safeJsonFetch(`/playmaking_tracking/${teamId}-${season}.json`),
      safeJsonFetch(`/hustle/${teamId}-${season}.json`),
      safeJsonFetch(`/hustle_splits/${teamId}-${season}.json`),
      safeJsonFetch(`/team_player_stats-${teamId}-${season}.json`),
      safeJsonFetch(`/hawksData-${season}.json`),
    ]).then(([shoot, def, play, hust, hustSplit, stats, hawksData]) => {
      if (cancelled) return
      setShootingTracking(pick(shoot, 'shooting_tracking'))
      setDefenseTracking(pick(def, 'defense_tracking'))
      setPlaymakingTracking(pick(play, 'playmaking_tracking'))
      setHustle(pickSplit(hustSplit, 'hustle') || pick(hust, 'hustle'))
      // Per-team stats file keys players by `.id` (same as league_leaderboards),
      // and each row IS the full trad+adv stats block — no sub-key pick like
      // the tracking files. Grab the whole row for this player.
      // hawksData fallback for Hawks-custom metrics that may be null in
      // team_player_stats when the player's current-team sample is too
      // small (e.g., mid-season-traded Hawks players: their WAS/other-team
      // file has null for FFOS/PIS pctiles because of threshold-gated
      // computation on a 5-game sample). If the player was on the Hawks
      // at any point this season (they appear in hawksData), use the
      // hawksData values to fill in nulls on their team_player_stats
      // entry. Does NOT overwrite non-null values from team_player_stats.
      const hawksEntry = hawksData?.players?.find((p) => p.id === playerId)
      const mergeHawksNulls = (base) => {
        if (!hawksEntry || !base) return base
        const out = { ...base }
        for (const [k, v] of Object.entries(hawksEntry)) {
          if (out[k] == null && v != null) out[k] = v
        }
        return out
      }
      const primaryEntry = stats?.players?.find((p) => p.id === playerId)
      if (primaryEntry) {
        setPlayerStats(mergeHawksNulls(primaryEntry))
        return
      }
      // Fallback for mid-season trades: when the roster says a player is on
      // Team B (their new team), but Team B's team_player_stats file hasn't
      // been rebuilt to include them yet (or they were only recently
      // acquired), their full-season aggregated stats still live under
      // whichever team the NBA.com pipeline currently files them with —
      // often their PREVIOUS team until the next full refresh. Scan every
      // other team's file to find them and use that entry so the profile
      // and compare views show full-season merged stats instead of blanks.
      // (Dec 17, 2026: addresses the Aaron Gordon DEN→LAC trade case and
      // every historical mid-season trade in older seasons.)
      const otherTeamIds = Object.values(TRICODE_TO_TEAM_ID).filter((tid) => tid !== teamId)
      Promise.all(
        otherTeamIds.map((tid) =>
          safeJsonFetch(`/team_player_stats-${tid}-${season}.json`),
        ),
      ).then((files) => {
        if (cancelled) return
        for (const file of files) {
          const entry = file?.players?.find((p) => p.id === playerId)
          if (entry) {
            setPlayerStats(mergeHawksNulls(entry))
            return
          }
        }
        setPlayerStats(null)
      })
    })
    return () => { cancelled = true }
  }, [playerId, season, teamId])

  if (gameLog.status === 'loading') return <div className="profile-missing"><p>Loading…</p></div>
  if (gameLog.status === 'none') {
    return (
      <div className="profile-missing">
        <p>Player not found.</p>
        <button type="button" onClick={() => navigate(-1)} className="profile-back"
                style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'inherit' }}>
          ← Back
        </button>
      </div>
    )
  }

  // Resolve displayable name / position / team. Game log has name;
  // roster lookup (if it hit) has position + team display name.
  const name = gameLog.data.player_name
  const position = roster.entry?.position ?? null
  const teamName = roster.team?.name ?? gameLog.data.team_tricode_latest ?? '—'
  // Minimal "player" shape for GameLogsTab (only needs .id + .name).
  const playerLike = { id: playerId, name }
  const headshotUrl = `${import.meta.env.BASE_URL}nba-headshots/${playerId}.png`

  return (
    <div className="player-profile">
<BackLink className="profile-back" />

      <header className="profile-header">
        <img
          src={headshotUrl}
          alt={name}
          className="profile-headshot"
          width="1040"
          height="760"
          onError={(e) => (e.target.style.visibility = 'hidden')}
        />
        <div className="profile-identity">
          <h1>
            {name}
            {injury && <InjuryBadge status={injury.status} reason={injury.reason} />}
          </h1>
          <p className="profile-meta">
            {position ?? '—'}
            {playerStats?.age != null && ` · Age ${Math.round(playerStats.age)}`}
            {' · '}{teamName}
          </p>
          <CompareSelector currentPlayerId={playerId} options={leaguePlayers} ariaLabel="Compare with another player" />
          {/* Career Comparison button — mirrors the Hawks profile. Non-Hawks
              career files live at /careers/<playerId>-<season>.json (built
              daily by transform_player_career.py since Dec 9, extended to
              all 498 league players). Historical pctile coverage goes back
              to 2000-01 as of Dec 15 PM; players with older seasons will
              show those rows without pctile shading. */}
          <Link to={`/career/${playerId}`} className="compare-career-btn">
            Career Comparison →
          </Link>
        </div>
      </header>

      {/* 7-tab layout (Option A Dec 6 → Option C Phase 1 Dec 6 PM →
          Traditional + Advanced added Dec 6 PM, 2026). Order matches
          HawksProfile: Traditional / Advanced / Hustle / Shot Charts /
          Game Logs / Tracking / RAPM. All reuse the same components
          HawksProfile uses. The "enriched" player object built below
          merges per-team stats + zones + tracking blocks so the tabs
          can read the fields they expect regardless of source file.
          Deferred to Option C Phase 2: Career Comparison link (needs
          per-player career files for the full league — see #39). */}
      <Tabs
        tabs={[
          {
            key: 'stats',
            label: 'Stats',
            // Dec 23, 2026: Traditional / Advanced / Hustle consolidated
            // under a single outer tab. Props threaded into each sub-view
            // match the pre-consolidation shape exactly so nothing moves
            // in the actual tab content.
            content: <StatsTab
              traditional={<TraditionalTab
                player={{ ...(playerStats || {}), id: playerId, name, zones: zones || undefined }}
                leagueBaseline={leagueBaseline}
                season={season}
              />}
              advanced={<AdvancedTab player={{
                ...(playerStats || {}),
                id: playerId,
                name,
                shooting_tracking: shootingTracking,
                defense_tracking: defenseTracking,
              }} />}
              hustle={<HustleTab player={{ id: playerId, name, hustle }} />}
            />,
          },
          {
            key: 'clutch',
            label: 'Clutch',
            content: <ClutchTab playerId={playerId} season={season} />,
          },
          {
            key: 'shot-charts',
            label: 'Shot Charts',
            content: <ShotChartTab
              player={{ id: playerId, name, zones: zones || {} }}
              season={season}
              leagueBaseline={leagueBaseline}
            />,
          },
          {
            key: 'game-logs',
            label: 'Game Logs',
            content: <GameLogsTab player={playerLike} season={season} />,
          },
          {
            key: 'tracking',
            label: 'Tracking',
            content: <TrackingTab player={{
              id: playerId,
              name,
              shooting_tracking: shootingTracking,
              defense_tracking: defenseTracking,
              playmaking_tracking: playmakingTracking,
            }} />,
          },
          {
            key: 'rapm',
            label: 'RAPM',
            content: <RapmTab
              players={[{
                id: playerId,
                name,
                rapm: { '1yr': rapm1yr, '3yr': rapm3yr },
                rapm_history: rapmHistory || undefined,
              }]}
              singlePlayer={true}
            />,
          },
        ]}
      />
    </div>
  )
}

// Game Logs tab — per-game box-score style table for the player this season.
// Data source: /player_game_logs/<player_id>-<season>.json (one per NBA player,
// written by pipeline/transform_player_game_logs.py — matches bbref's player
// game log layout minus GS, which NBA's LeagueGameLog endpoint doesn't return).
//
// Styling mirrors Player Stats > Per Game: .table-wrap + .player-stats classes
// so cell padding/font/zebra striping are consistent site-wide. Two summary
// rows at the bottom (Totals + Averages) use .game-logs-summary / top border
// + bold to separate them from the per-game rows.
function GameLogsTab({ player, season }) {
  const [state, setState] = useState({ status: 'loading', data: null, error: null })

  useEffect(() => {
    let cancelled = false
    const url = `${import.meta.env.BASE_URL}player_game_logs/${player.id}-${season}.json`
    fetch(url)
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        return r.json()
      })
      .then((data) => { if (!cancelled) setState({ status: 'ok', data, error: null }) })
      .catch((err) => { if (!cancelled) setState({ status: 'err', data: null, error: err.message }) })
    return () => { cancelled = true }
  }, [player.id, season])

  if (state.status === 'loading') {
    return <section className="profile-stats"><h2>Game Logs</h2><p>Loading…</p></section>
  }
  if (state.status === 'err' || !state.data) {
    return (
      <section className="profile-stats">
        <h2>Game Logs</h2>
        <p style={{ color: 'var(--text-dim)', fontSize: 13 }}>
          No game logs available for {player.name} yet.
        </p>
      </section>
    )
  }

  const { games, totals, averages } = state.data
  if (!games || games.length === 0) {
    return (
      <section className="profile-stats">
        <h2>Game Logs</h2>
        <p style={{ color: 'var(--text-dim)', fontSize: 13 }}>
          No games played yet this season.
        </p>
      </section>
    )
  }

  return (
    <section className="profile-stats">
      <h2>Game Logs</h2>
      <div className="table-wrap">
        <table className="player-stats game-logs-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>Opp</th>
              <th>Result</th>
              <th>MIN</th>
              <th>FG</th><th>FGA</th><th>FG%</th>
              <th>3P</th><th>3PA</th><th>3P%</th>
              <th>FT</th><th>FTA</th><th>FT%</th>
              <th>TS%</th><th>eFG%</th>
              <th>ORB</th><th>DRB</th><th>TRB</th>
              <th>AST</th><th>STL</th><th>BLK</th><th>TOV</th><th>PF</th><th>PTS</th>
              <th>+/-</th>
            </tr>
          </thead>
          <tbody>
            {games.map((g) => (
              <GameLogRow key={g.game_id} g={g} />
            ))}
          </tbody>
          <tfoot>
            <SummaryRow label="Totals"   r={totals}   kind="totals"   />
            <SummaryRow label="Averages" r={averages} kind="averages" />
          </tfoot>
        </table>
      </div>
    </section>
  )
}

// One per-game row. Date → box score; Opp → team page. "@" prefix for away.
function GameLogRow({ g }) {
  const oppDisplay = g.home ? g.opp_tricode : `@${g.opp_tricode}`
  const resultStr =
    g.team_pts != null && g.opp_pts != null
      ? `${g.wl} ${g.team_pts}-${g.opp_pts}`
      : g.wl || ''
  return (
    <tr>
      <td><Link to={`/games/${g.game_id}`} className="player-link">{g.date}</Link></td>
      <td><Link to={`/${g.opp_tricode}`} className="player-link">{oppDisplay}</Link></td>
      <td>{resultStr}</td>
      <td>{gl_int(g.min)}</td>
      <td>{gl_int(g.fgm)}</td><td>{gl_int(g.fga)}</td><td>{gl_pct(g.fg_pct)}</td>
      <td>{gl_int(g.fg3m)}</td><td>{gl_int(g.fg3a)}</td><td>{gl_pct(g.fg3_pct)}</td>
      <td>{gl_int(g.ftm)}</td><td>{gl_int(g.fta)}</td><td>{gl_pct(g.ft_pct)}</td>
      <td>{gl_pct(g.ts_pct)}</td><td>{gl_pct(g.efg_pct)}</td>
      <td>{gl_int(g.oreb)}</td><td>{gl_int(g.dreb)}</td><td>{gl_int(g.reb)}</td>
      <td>{gl_int(g.ast)}</td><td>{gl_int(g.stl)}</td><td>{gl_int(g.blk)}</td>
      <td>{gl_int(g.tov)}</td><td>{gl_int(g.pf)}</td><td>{gl_int(g.pts)}</td>
      <td>{gl_signed(g.plus_minus)}</td>
    </tr>
  )
}

// Totals / Averages row. kind='totals' renders counting stats as integers
// (season sums); kind='averages' uses 1-decimal per-game values. Percentages
// in BOTH kinds come from season totals (ratio-of-ratios safe), so the two
// rows read the same pct values for FG%/3P%/FT%/TS%/eFG%.
function SummaryRow({ label, r, kind }) {
  if (!r) return null
  const fmtCount = kind === 'averages' ? gl_dec : gl_int
  return (
    <tr className="game-logs-summary">
      <td colSpan={3} style={{ fontWeight: 700 }}>
        {label}{kind === 'totals' ? ` (${r.games} GP)` : ''}
      </td>
      <td>{fmtCount(r.min)}</td>
      <td>{fmtCount(r.fgm)}</td><td>{fmtCount(r.fga)}</td><td>{gl_pct(r.fg_pct)}</td>
      <td>{fmtCount(r.fg3m)}</td><td>{fmtCount(r.fg3a)}</td><td>{gl_pct(r.fg3_pct)}</td>
      <td>{fmtCount(r.ftm)}</td><td>{fmtCount(r.fta)}</td><td>{gl_pct(r.ft_pct)}</td>
      <td>{gl_pct(r.ts_pct)}</td><td>{gl_pct(r.efg_pct)}</td>
      <td>{fmtCount(r.oreb)}</td><td>{fmtCount(r.dreb)}</td><td>{fmtCount(r.reb)}</td>
      <td>{fmtCount(r.ast)}</td><td>{fmtCount(r.stl)}</td><td>{fmtCount(r.blk)}</td>
      <td>{fmtCount(r.tov)}</td><td>{fmtCount(r.pf)}</td><td>{fmtCount(r.pts)}</td>
      <td>{gl_signed(r.plus_minus)}</td>
    </tr>
  )
}

// Local formatters — Kevin's call is BLANK for null percentages (not dash,
// not .000). Counting stats as integers; averages with 1 decimal; +/- signed.
// Intentionally not reusing fmt/pct/num from PlayerStatsTable because those
// render '—' for null and this table wants blanks.
function gl_int(v)    { return v == null ? '' : Math.round(v).toLocaleString() }
function gl_dec(v)    { return v == null ? '' : v.toFixed(1) }
function gl_pct(v)    { return v == null ? '' : (v * 100).toFixed(1) + '%' }
function gl_signed(v) {
  if (v == null) return ''
  const n = Math.round(v)
  return (n > 0 ? '+' : '') + n
}


function TrendTab({ player, gameLogs, onoff }) {
  const [windowSize, setWindowSize] = useState(DEFAULT_WINDOW)
  const onoffEntry = onoff?.players?.find?.((p) => p.player_id === player.id)

  // Find the player's game-log entry (by NBA personId → playerData.id).
  const playerLog = gameLogs?.players?.find((p) => p.id === player.id)
  if (!gameLogs) {
    return <div className="tab-placeholder">Trend data isn't loaded yet.</div>
  }
  if (!playerLog || playerLog.games.length < 3) {
    return (
      <div className="tab-placeholder">
        Not enough regular-season games yet to show trends for {player.name}.
        Comes back in after 3 games.
      </div>
    )
  }
  // Hide window options that exceed the player's game count — same behavior
  // as the Trends page team-wide picker.
  const availableOptions = WINDOW_OPTIONS.filter(
    (n) => n <= playerLog.games.length || n === WINDOW_OPTIONS[0]
  )
  const effectiveWindow = availableOptions.includes(windowSize)
    ? windowSize
    : availableOptions[availableOptions.length - 1] || WINDOW_OPTIONS[0]

  return (
    <section className="profile-trend">
      <div className="trends-window-group" role="group" aria-label="Rolling window size">
        <span className="trends-window-label">Rolling window:</span>
        {availableOptions.map((n) => (
          <button
            key={n}
            type="button"
            className={`trends-window-btn ${n === effectiveWindow ? 'active' : ''}`}
            onClick={() => setWindowSize(n)}
          >
            Last {n}
          </button>
        ))}
      </div>

      {/* Column header + the player row itself, wrapped in the same
          horizontal-scroll container so they scroll together. */}
      <div className="trends-players-scroll profile-trend-scroll">
        <div className="trends-players-head">
          <div className="trends-player-name-head">Player</div>
          {PLAYER_STATS.map((s) => (
            <div key={s.key} className="trends-stat-head">{s.label}</div>
          ))}
        </div>
        <PlayerTrendRow player={playerLog} windowSize={effectiveWindow} onoffEntry={onoffEntry} />
      </div>
    </section>
  )
}


/**
 * Tiny inline badge shown next to a player's name on their profile page
 * when the NBA official injury report lists them as Out / Questionable /
 * Doubtful / etc. Title attribute surfaces status + reason on hover.
 */
function InjuryBadge({ status, reason }) {
  const label = reason ? `${status} — ${reason}` : status
  return (
    <span className="injury-badge" title={label} aria-label={`Injury status: ${label}`}>
      🏥
    </span>
  )
}
