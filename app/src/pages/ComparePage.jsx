import { useEffect, useRef, useState } from 'react'
import CustomDropdown from '../components/CustomDropdown.jsx'
import { useParams, Link, useNavigate } from 'react-router-dom'
import { useActiveTeam } from '../contexts/TeamContext'
import { TRICODE_TO_TEAM_ID } from '../lib/teamIds'
import Tabs from '../components/Tabs'
import ShotChart from '../components/ShotChart'
import { downloadNodeAsPng } from '../utils/downloadImage'

// Multi-player compare page (Phase 1, Nov 24). Supports 2-5 players at once.
// Layout is "label on the left + one bar column per player" — mirrors the
// 3+ player layout on Baseball Savant's player comparison tool. A later
// Phase 2 may add the fancy mirrored head-to-head layout for n === 2.
//
// URL format: /compare/<id1,id2[,id3[,id4[,id5]]]>. Comma-separated so a
// dynamic route param works (vs. awkward nested optional path segments).

const MIN_PLAYERS = 2
const MAX_PLAYERS = 5

// ───────── Row config pattern (shared with Phase 1 interim build) ─────────
// Each row carries `extract` + `pctile` closures so one row shape serves
// every tab regardless of how the stat is nested on the player object.
const flat = (key, label, format, invert) => ({
  key, label, format, invert,
  extract: p => p?.[key],
  pctile:  p => p?.[`${key}_pctile`],
})
const nested = (block, key, label, format, invert) => ({
  key: `${block}_${key}`, label, format, invert,
  extract: p => p?.[block]?.[key]?.value,
  pctile:  p => p?.[block]?.[key]?.pctile,
})

// ───────── Traditional ─────────
// Nov 25: Traditional tab split into two groups with a Hawks-red divider
// between them (uses CompareBarsGrouped — same renderer the Advanced tab
// uses for its 4 groups). Team ratings surface at the top because a visitor
// scanning five players wants the "who's the better overall player on the
// floor" answer before the per-stat breakdowns. DRtg, TOV, and TOV%
// no longer need frontend inversion — after #34 Phase 1 their pctiles are
// stored already-inverted upstream (low DRtg = high stored pctile).
// (GP + MPG removed Nov 24 — no league pctile, nothing to color-code.)
const TRADITIONAL_GROUPS = [
  [
    flat('net_rating',  'NetRtg', 'num1'),
    flat('off_rating',  'ORtg',   'num1'),
    flat('def_rating',  'DRtg',   'num1'),
  ],
  [
    flat('ppg',         'PPG',    'num1'),
    flat('rpg',         'RPG',    'num1'),
    flat('apg',         'APG',    'num1'),
    flat('spg',         'SPG',    'num1'),
    flat('bpg',         'BPG',    'num1'),
    flat('tov',         'TOV',    'num1'),
    flat('fg_pct',      'FG%',    'pct'),
    flat('fg3_pct',     '3P%',    'pct'),
    flat('ft_pct',      'FT%',    'pct'),
    flat('ts_pct',      'TS%',    'pct'),
    flat('efg_pct',     'eFG%',   'pct'),
    // Nov 25: USG%, AST%, TOV% removed — they're advanced rate stats (not
    // basic counting stats) and already live on the Advanced tab. Keeping
    // them on Traditional too meant the same metric showed up twice across
    // the two tabs, with the user having to remember which was which. The
    // Traditional tab now mirrors the player profile's "vs. League" section
    // exactly, which excludes these three for the same reason.
  ],
]

// ───────── Advanced ─────────
// Mirrors the 4-group layout on each player profile's AdvancedTab so this
// compare view reads as a side-by-side version of what users already know.
const ADVANCED_GROUPS = [
  [
    flat('reb_pct',  'REB%', 'pct'),
    flat('ast_pct',  'AST%', 'pct'),
    flat('stl_pct',  'STL%', 'pct'),
    flat('blk_pct',  'BLK%', 'pct'),
    flat('tov_pct',  'TOV%', 'pct'),
    flat('efg_pct',  'eFG%', 'pct'),
    flat('ts_pct',   'TS%',  'pct'),
    flat('fta_rate', 'FTr',  'num3'),
  ],
  [
    { key: 'cs_fg3_pct', label: 'C&S 3P%', format: 'pct',
      extract: p => p?.shooting_tracking?.cs?.fg3_pct?.value,
      pctile:  p => p?.shooting_tracking?.cs?.fg3_pct?.pctile },
    { key: 'pu_fg3_pct', label: 'Pull-Up 3P%', format: 'pct',
      extract: p => p?.shooting_tracking?.pullup?.fg3_pct?.value,
      pctile:  p => p?.shooting_tracking?.pullup?.fg3_pct?.pctile },
  ],
  [
    { key: 'd_fg_pct', label: 'DFG% Allowed', format: 'pct', invert: true,
      extract: p => p?.defense_tracking?.d_fg_pct?.value,
      pctile:  p => p?.defense_tracking?.d_fg_pct?.pctile },
    { key: 'd_plusminus', label: 'DFG+/- vs Norm', format: 'pct_signed', invert: true,
      extract: p => p?.defense_tracking?.pct_plusminus?.value,
      pctile:  p => p?.defense_tracking?.pct_plusminus?.pctile },
  ],
  [
    flat('per',      'PER',  'num1'),
    flat('ffos',     'FFOS', 'num1'),
    flat('pis',      'PIS',  'num1'),
    flat('twi_plus', 'TWI+', 'num1'),
  ],
]

// ───────── Hustle ─────────
const HUSTLE_ROWS = [
  nested('hustle', 'contested_shots',       'Contested Shots',  'num1'),
  nested('hustle', 'contested_shots_2pt',   'Contested 2PT',    'num1'),
  nested('hustle', 'contested_shots_3pt',   'Contested 3PT',    'num1'),
  nested('hustle', 'deflections',           'Deflections',      'num1'),
  nested('hustle', 'loose_balls_recovered', 'Loose Balls',      'num1'),
  nested('hustle', 'charges_drawn',         'Charges Drawn',    'num1'),
  nested('hustle', 'screen_assists',        'Screen Assists',   'num1'),
  nested('hustle', 'screen_ast_pts',        'Screen Ast. PTS',  'num1'),
  nested('hustle', 'box_outs',              'Box Outs',         'num1'),
  nested('hustle', 'pct_box_outs_off',      'Off. Box Out %',   'pct'),
  nested('hustle', 'pct_box_outs_def',      'Def. Box Out %',   'pct'),
]

function formatStatValue(value, format) {
  if (value == null || Number.isNaN(value)) return '—'
  if (format === 'pct')        return `${(value * 100).toFixed(1)}%`
  if (format === 'pct_raw')    return `${Number(value).toFixed(1)}%`
  if (format === 'pct_signed') {
    const n = value * 100
    return `${n > 0 ? '+' : ''}${n.toFixed(1)}%`
  }
  if (format === 'num3')       return Number(value).toFixed(3)
  if (format === 'int')        return `${Math.round(value)}`
  return Number(value).toFixed(1)
}

// Red / neutral / blue ramp copied from PlayerProfilePage so compare bars
// visually match profile bars exactly.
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

// ───────── Bar + Row renderers ─────────

function CompareBar({ pctile, value, invert, format }) {
  const colorPctile = invert && pctile != null ? 1 - pctile : pctile
  const bg = colorForPctile(colorPctile)
  const widthPct = pctile == null ? 0 : (colorPctile ?? 0) * 100
  const dotLabel = pctile == null ? '—' : Math.round((invert ? 1 - pctile : pctile) * 100)
  return (
    <div className="compare-bar">
      <div className="compare-bar-track">
        <div
          className="compare-bar-fill"
          style={{ width: `${widthPct}%`, backgroundColor: bg }}
        />
        {pctile != null && (
          <div
            className="compare-bar-dot"
            style={{ left: `${widthPct}%`, backgroundColor: bg }}
          >
            {dotLabel}
          </div>
        )}
      </div>
      <div className="compare-bar-value">{formatStatValue(value, format)}</div>
    </div>
  )
}

/** One stat row: [label (left-aligned)] + [one bar per player]. The grid
 * column template is set inline so it adapts to how many players we're
 * comparing — "120px repeat(N, 1fr)" scales cleanly for 2 through 5. */
function CompareBarRow({ row, players }) {
  const tpl = {
    gridTemplateColumns: `120px repeat(${players.length}, 1fr)`,
    // Exposed for the mobile @media override so its shrunk grid tracks
    // the real player count (2–5) instead of being hard-coded.
    '--compare-n': players.length,
  }
  return (
    <div className="compare-bar-row" style={tpl}>
      <div className="compare-bar-row-label">{row.label}</div>
      {players.map(p => (
        <CompareBar
          key={p.id}
          pctile={row.pctile(p)}
          value={row.extract(p)}
          invert={row.invert}
          format={row.format}
        />
      ))}
    </div>
  )
}

function CompareBars({ rows, players }) {
  return (
    <div className="compare-bars">
      {rows.map(r => (
        <CompareBarRow key={r.key} row={r} players={players} />
      ))}
    </div>
  )
}

function CompareBarsGrouped({ groups, players }) {
  return (
    <div className="compare-bars">
      {groups.map((group, gIdx) => (
        <div key={gIdx}>
          {gIdx > 0 && <div className="compare-bar-divider" />}
          {group.map(r => (
            <CompareBarRow key={r.key} row={r} players={players} />
          ))}
        </div>
      ))}
    </div>
  )
}

/** Show a placeholder iff NO player on the page has the nested block — if
 * even one player has it, we render all rows (missing players just render
 * empty bars + "—"). That matches how the profile Hustle/Clutch tabs
 * degrade when the player has no data. */
function CompareBarsMaybeMissing({ rows, players, block, missingLabel }) {
  if (players.every(p => !p?.[block])) {
    return (
      <div className="tab-placeholder">
        <p>None of these players have {missingLabel} data this season.</p>
      </div>
    )
  }
  return <CompareBars rows={rows} players={players} />
}

// ───────── Player card (header strip) ─────────

/** One player header card — headshot + name + pos/age + optional remove X.
 * Remove button hidden when we're already at MIN_PLAYERS so the compare
 * never collapses below 2 players. */
function PlayerCard({ player, canRemove, onRemove }) {
  const url = `/nba-headshots/${player.id}.png`
  return (
    <div className="compare-player-card-wrap">
      {canRemove && (
        <button
          type="button"
          className="compare-remove-btn"
          onClick={onRemove}
          aria-label={`Remove ${player.name} from comparison`}
        >
          ×
        </button>
      )}
      <Link to={`/players/${player.id}`} className="compare-player-card">
        <img
          src={url}
          alt={player.name}
          className="profile-headshot"
          onError={(e) => (e.target.style.visibility = 'hidden')}
        />
        <h2>{player.name}</h2>
      </Link>
    </div>
  )
}

/** "+" button → opens an inline select to add another player (up to
 * MAX_PLAYERS). Filters out players already in the comparison. Hidden when
 * at MAX_PLAYERS. */
/** Shot Charts tab content — renders N ShotChart instances in a responsive
 * grid (4 cols on wide laptops, 2 cols at mid widths, 1 col on mobile) with
 * a single shared view toggle above so all charts switch together.
 *
 * Zones for the hex view come from either playerData.players[*].zones
 * (Hawks, from hawksData) or leaguePlayers[*].zones (non-Hawks, from
 * league_leaderboards). A player whose zones are missing just renders the
 * hex view with no shading — same behavior as PlayerProfilePage.
 *
 * Future v2 (per Kevin Dec 15 PM): zone-splits chip row under each chart
 * (Restricted Area / Paint / Mid-Range / Corner 3 / Above-break 3 FG%).
 * Deferred — ship charts first, see if the chips get missed.
 */
function CompareShotCharts({ players, season, leagueBaseline, leaguePlayers }) {
  const [view, setView] = useState('makes')  // shared across all N charts

  // Resolve zones per player: Hawks have .zones on their playerData entry,
  // non-Hawks need a lookup against leaguePlayers.
  const zonesLookup = new Map((leaguePlayers || []).map(p => [p.id, p.zones]))
  const chartsData = players.map(p => ({
    id: p.id,
    name: p.name,
    zones: p.zones || zonesLookup.get(p.id) || null,
  }))

  return (
    <div className="compare-shot-charts">
      {/* Shared view toggle — all N charts switch together. Suppresses
          the internal 4-button toggle on each chart via hideToggle. */}
      <div className="shot-chart-toggle compare-shot-charts-toggle">
        {[
          ['makes', 'Shot Chart'],
          ['heatmap', 'Heat Map'],
          ['hex', 'Hex Chart'],
          ['density', 'Shot Density'],
        ].map(([key, label]) => (
          <button
            key={key}
            type="button"
            className={`shot-chart-toggle-btn ${view === key ? 'active' : ''}`}
            onClick={() => setView(key)}
          >
            {label}
          </button>
        ))}
      </div>

      <div
        className="compare-shot-charts-grid"
        style={{ '--shot-grid-cols': chartsData.length }}
      >
        {chartsData.map(p => (
          <div key={p.id} className="compare-shot-chart-cell">
            <div className="compare-shot-chart-name">{p.name}</div>
            <ShotChart
              playerId={p.id}
              season={season}
              leagueBaseline={leagueBaseline}
              zones={p.zones}
              view={view}
              onViewChange={setView}
              hideToggle
            />
          </div>
        ))}
      </div>
    </div>
  )
}

function AddPlayerSlot({ options, currentIds, onAdd }) {
  const [picking, setPicking] = useState(false)
  const available = (options ?? []).filter(p => !currentIds.includes(p.id))
  if (available.length === 0) return null

  if (!picking) {
    return (
      <button
        type="button"
        className="compare-add-btn"
        onClick={() => setPicking(true)}
        aria-label="Add another player to the comparison"
      >
        +
      </button>
    )
  }
  return (
    <div className="compare-add-picker">
      <CustomDropdown
        autoFocus
        value=""
        placeholder="Add player…"
        onChange={(v) => {
          const id = Number(v)
          if (id) onAdd(id)
        }}
        onClose={() => setPicking(false)}
        options={available.map(p => ({ value: String(p.id), label: p.name }))}
        ariaLabel="Pick a player to add"
        searchable
      />
    </div>
  )
}

export default function ComparePage({ playerData, season, leagueBaseline }) {
  const { activeTricode } = useActiveTeam()
  const { ids } = useParams()
  const navigate = useNavigate()

  // Parse the comma-separated :ids segment into an array of ints.
  const idList = (ids || '').split(',').map(s => Number(s)).filter(n => Number.isFinite(n) && n > 0)

  // Hawks players come from playerData (richer — carries RAPM, career, every
  // nested block). Non-Hawks players come from their team's team_player_stats
  // file, lazy-fetched here. Lookup chain for a non-Hawks id:
  //   league_leaderboards (gives player → tricode) → TRICODE_TO_TEAM_ID →
  //   team_player_stats-<team_id>-<season>.json → the player entry.
  // Nested blocks the Hawks file carries but team_player_stats doesn't
  // (career, zones in some cases) just render as em-dashes via the Compare
  // tabs' existing missing-data handling. Phase 1 — pipeline-side data
  // parity is spec'd separately; see post-launch-followups.md.
  const [nonHawksPlayers, setNonHawksPlayers] = useState({})  // {id: playerObj}
  const [fetchError, setFetchError] = useState(null)
  // Full league players list (id + name + team) for the "+" picker so
  // users can add any player, not just Hawks. Fetched once on mount
  // regardless of URL contents. Same file the lazy-fetch below reads
  // for id → team mapping.
  const [leaguePlayers, setLeaguePlayers] = useState([])

  // Hawks hits come from the already-loaded prop.
  const hawksHits = idList
    .map(id => playerData?.players.find(p => p.id === id))
    .filter(Boolean)
  const hawksIdSet = new Set(hawksHits.map(p => p.id))
  const nonHawksIds = idList.filter(id => !hawksIdSet.has(id))

  // Fetch the full league players list once on mount so the "+" picker
  // can show every player, not just Hawks. Also feeds the id → team
  // lookup in the nonHawks useEffect below.
  useEffect(() => {
    let cancelled = false
    const season = playerData?.season || '2026-27'
    fetch(`/league_leaderboards-${season}.json`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (cancelled || !d?.players) return
        setLeaguePlayers(d.players)
      })
      .catch(() => {})
    return () => { cancelled = true }
  }, [playerData?.season])

  // Fetch non-Hawks player stats. Uses league_leaderboards to map id → team
  // tricode, then team_player_stats-<team_id>-<season>.json for full stats.
  // Hawks that happen to also appear via this path (shouldn't, but defensive)
  // are ignored since hawksHits already has them.
  useEffect(() => {
    const missing = nonHawksIds.filter(id => !(id in nonHawksPlayers))
    if (missing.length === 0) return
    if (leaguePlayers.length === 0) return  // wait for the league fetch to land
    let cancelled = false
    const season = playerData?.season || '2026-27'
    const run = async () => {
      const byId = new Map(leaguePlayers.map((p) => [p.id, p]))
        // Group missing ids by team_id so each team file is fetched once.
        const teamToIds = new Map()
        for (const id of missing) {
          const lbRow = byId.get(id)
          if (!lbRow?.team) continue
          const teamId = TRICODE_TO_TEAM_ID[lbRow.team]
          if (!teamId) continue
          if (!teamToIds.has(teamId)) teamToIds.set(teamId, [])
          teamToIds.get(teamId).push(id)
        }
      const additions = {}
      await Promise.all([...teamToIds.entries()].map(async ([teamId, wantedIds]) => {
        // Fetch stats + hustle in parallel. team_player_stats has
        // shooting_tracking + defense_tracking blocks already; hustle lives
        // in its own per-team file (same pattern NonHawksProfile uses).
        // Merging hustle onto the player entry lets Compare's Hustle tab
        // render for non-Hawks.
        const [tf, hf] = await Promise.all([
          fetch(`/team_player_stats-${teamId}-${season}.json`)
            .then((r) => (r.ok ? r.json() : null)).catch(() => null),
          fetch(`/hustle/${teamId}-${season}.json`)
            .then((r) => (r.ok ? r.json() : null)).catch(() => null),
        ])
        if (!tf?.players) return
        const hustleById = new Map((hf?.players || []).map((p) => [p.id, p.hustle]))
        for (const id of wantedIds) {
          const entry = tf.players.find((p) => p.id === id)
          if (!entry) continue
          const hustleBlock = hustleById.get(id)
          additions[id] = hustleBlock ? { ...entry, hustle: hustleBlock } : entry
        }
      }))
      if (cancelled) return
      if (Object.keys(additions).length > 0) {
        setNonHawksPlayers((prev) => ({ ...prev, ...additions }))
      }
    }
    run().catch(() => { if (!cancelled) setFetchError('fetch failed') })
    return () => { cancelled = true }
  }, [nonHawksIds.join(','), leaguePlayers, playerData?.season])

  // Final players list — preserve the URL's id order so column order
  // matches what the user typed.
  const players = idList
    .map(id => hawksHits.find(p => p.id === id) || nonHawksPlayers[id])
    .filter(Boolean)

  const pageRef = useRef(null)
  const handleDownload = async () => {
    if (players.length < MIN_PLAYERS) return
    const name = players.map(p => p.name).join('-vs-')

    // On mobile the compare table lives inside .compare-scroll-wrap with
    // overflow-x: auto so N × 95px columns can scroll horizontally. At
    // capture time that means html2canvas only sees the ~390px of
    // visible columns; the rest are off-screen and get cropped out of
    // the PNG. Temporarily expand each scroll-wrap to its full
    // scrollWidth (and switch to overflow: visible) so the whole table
    // renders inline, then restore the original styles once capture is
    // done — the user never sees the intermediate state.
    const scrollWraps = pageRef.current
      ? Array.from(pageRef.current.querySelectorAll('.compare-scroll-wrap'))
      : []
    const saved = scrollWraps.map(el => ({
      el,
      width: el.style.width,
      overflow: el.style.overflow,
    }))
    for (const el of scrollWraps) {
      el.style.width = `${el.scrollWidth}px`
      el.style.overflow = 'visible'
    }

    try {
      await downloadNodeAsPng(pageRef.current, name, {
        ignoreSelector: '.compare-top-bar,.compare-remove-btn,.compare-add-btn,.compare-add-picker',
      })
    } finally {
      for (const s of saved) {
        s.el.style.width = s.width
        s.el.style.overflow = s.overflow
      }
    }
  }

  // URL mutators — adding/removing a player replaces the ids segment and
  // navigates. React Router re-renders this component with the new params.
  const replaceIds = (newIds) => navigate(`/compare/${newIds.join(',')}`)
  const removePlayer = (id) => {
    if (players.length <= MIN_PLAYERS) return
    replaceIds(players.filter(p => p.id !== id).map(p => p.id))
  }
  const addPlayer = (id) => {
    if (players.length >= MAX_PLAYERS) return
    replaceIds([...players.map(p => p.id), id])
  }

  if (players.length < MIN_PLAYERS) {
    // If there are still ids waiting on their non-Hawks fetch, show a
    // loading state instead of the "not found" fallback. Only render the
    // fallback once all ids have had a chance to resolve.
    const stillFetching = nonHawksIds.some((id) => !(id in nonHawksPlayers)) && !fetchError
    if (stillFetching) {
      return <div className="compare-loading"><p>Loading players…</p></div>
    }
    return (
      <div className="profile-missing">
        <p>Need at least {MIN_PLAYERS} valid players to compare.</p>
        <Link to={`/${activeTricode}/players`}>← Back to all players</Link>
      </div>
    )
  }

  const canRemove = players.length > MIN_PLAYERS

  return (
    <div className="compare-page" ref={pageRef}>
      <div className="compare-top-bar">
        <Link to={`/players/${players[0].id}`} className="profile-back">← Back to {players[0].name}</Link>
        <button type="button" className="save-png-btn" onClick={handleDownload}>Save PNG</button>
      </div>

      {/* Dec 26 PM: player-card header moved from Tabs' renderBetween
          slot INTO each tab's content, wrapped alongside the bars in a
          .compare-scroll-wrap div. This gives both the header row and
          the stat rows a single horizontal scroll context on mobile —
          one swipe moves them together, keeping each headshot aligned
          over its stat column while scrolling.
          Shot Charts tab doesn't overflow (we size it to fit all N
          players on one row), so the wrapper's scroll just doesn't
          activate there. */}
      {(() => {
        const headerEl = (
          <header
            className="compare-header compare-header-multi"
            style={{
              gridTemplateColumns: `120px repeat(${players.length}, 1fr)`,
              '--compare-n': players.length,
            }}
          >
            <div className="compare-header-label-cell" />
            {players.map(p => (
              <PlayerCard
                key={p.id}
                player={p}
                canRemove={canRemove}
                onRemove={() => removePlayer(p.id)}
              />
            ))}
            {players.length < MAX_PLAYERS && (
              <AddPlayerSlot
                options={leaguePlayers.length > 0 ? leaguePlayers : (playerData?.players || [])}
                currentIds={players.map(p => p.id)}
                onAdd={addPlayer}
              />
            )}
          </header>
        )
        const wrap = (content) => (
          <div className="compare-scroll-wrap">
            {headerEl}
            {content}
          </div>
        )
        return (
          <Tabs
            tabs={[
              {
                key: 'traditional',
                label: 'Traditional',
                content: wrap(<CompareBarsGrouped groups={TRADITIONAL_GROUPS} players={players} />),
              },
              {
                key: 'advanced',
                label: 'Advanced',
                content: wrap(<CompareBarsGrouped groups={ADVANCED_GROUPS} players={players} />),
              },
              {
                key: 'hustle',
                label: 'Hustle',
                content: wrap(<CompareBarsMaybeMissing rows={HUSTLE_ROWS} players={players}
                            block="hustle" missingLabel="hustle" />),
              },
              {
                key: 'shot-charts',
                label: 'Shot Charts',
                content: wrap(
                  <CompareShotCharts
                    players={players}
                    season={season}
                    leagueBaseline={leagueBaseline}
                    leaguePlayers={leaguePlayers}
                  />
                ),
              },
            ]}
          />
        )
      })()}
    </div>
  )
}
