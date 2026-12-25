import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useActiveTeam } from '../contexts/TeamContext'
import TeamPicker from '../components/TeamPicker'

/**
 * Lineups tab — section toggle lets the user switch between views.
 *   - "On/Off": per-player split of team Net Rating when that player is on
 *     court vs. off court, plus the Swing (On - Off).
 *   - "5-Man" / "4-Man" / "3-Man" / "2-Man": every N-man group that's
 *     played together this season for the active team.
 *
 * Phase 2 (Dec 3 PM): self-fetches per-team data based on useActiveTeam,
 * reading from the per-team files written by transform_league_lineups
 * (introduced same session). Old Hawks-only /lineups/<season>/latest-*.json
 * paths are orphaned; nothing reads them anymore.
 *
 * Data (per active team):
 *   /lineups/<season>/<team_id>/latest-5man.json
 *   /lineups/<season>/<team_id>/latest-4man.json
 *   /lineups/<season>/<team_id>/latest-3man.json
 *   /lineups/<season>/<team_id>/latest-2man.json
 *   /lineups/<season>/<team_id>/latest-onoff.json
 */

const SECTIONS = [
  { id: 'onoff',  label: 'On/Off' },
  { id: '5man',   label: '5-Man'  },
  { id: '4man',   label: '4-Man'  },
  { id: '3man',   label: '3-Man'  },
  { id: '2man',   label: '2-Man'  },
  { id: 'clutch', label: 'Clutch' },
]

const DEFAULT_SECTION = 'onoff'

export default function LineupsPage({ season = '2026-27' }) {
  const { activeTeamId, activeTricode } = useActiveTeam()
  const [section, setSection] = useState(() => {
    if (typeof window === 'undefined') return DEFAULT_SECTION
    const q = new URLSearchParams(window.location.search).get('section')
    return SECTIONS.some(s => s.id === q) ? q : DEFAULT_SECTION
  })
  const [data, setData] = useState({
    lineups5: null, lineups4: null, lineups3: null, lineups2: null, onoff: null,
    clutch: null,
  })

  useEffect(() => {
    if (!activeTeamId || !season) return
    let cancelled = false
    setData({ lineups5: null, lineups4: null, lineups3: null, lineups2: null, onoff: null, clutch: null })

    const base = `/lineups/${season}/${activeTeamId}`
    const read = (name) =>
      fetch(`${base}/${name}`).then((r) => (r.ok ? r.json() : null)).catch(() => null)

    // Clutch data lives at a different path — it's a single league-wide
    // file written by pipeline/transform_pbp_lineups.py (Ship 2 of the PBP
    // plan), keyed by team_id at the top level. We extract the active
    // team's entries after fetching.
    const readClutch = () =>
      fetch(`/lineup_clutch-${season}.json`)
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => (d ? { lineups: d.teams?.[String(activeTeamId)] ?? [] } : null))
        .catch(() => null)

    Promise.all([
      read('latest-5man.json'),
      read('latest-4man.json'),
      read('latest-3man.json'),
      read('latest-2man.json'),
      read('latest-onoff.json'),
      readClutch(),
    ]).then(([l5, l4, l3, l2, oo, cl]) => {
      if (cancelled) return
      setData({ lineups5: l5, lineups4: l4, lineups3: l3, lineups2: l2, onoff: oo, clutch: cl })
    })

    return () => { cancelled = true }
  }, [activeTeamId, season])

  const groupData = {
    '5man': data.lineups5,
    '4man': data.lineups4,
    '3man': data.lineups3,
    '2man': data.lineups2,
  }
  const groupSize = { '5man': 5, '4man': 4, '3man': 3, '2man': 2 }

  return (
    <div className="lineups-page">
      {/* Dec 23, 2026: on-page team switcher — Q2=A reuse <TeamPicker>. */}
      <div className="page-team-switcher"><TeamPicker /></div>
      <div className="lineups-section-toggle">
        {SECTIONS.map((s) => (
          <button
            key={s.id}
            type="button"
            className={`lineups-section-btn ${section === s.id ? 'active' : ''}`}
            onClick={() => setSection(s.id)}
          >
            {s.label}
          </button>
        ))}
      </div>

      {section === 'onoff' && <OnOffView data={data.onoff} tricode={activeTricode} />}
      {section === 'clutch' && <ClutchView data={data.clutch} tricode={activeTricode} />}
      {section in groupData && (
        <GroupManView
          data={groupData[section]}
          groupSize={groupSize[section]}
          tricode={activeTricode}
        />
      )}
    </div>
  )
}

/* ─── On/Off view ───────────────────────────────────────────────── */

const ONOFF_COLS = [
  { key: 'player_name',    label: 'Player',  align: 'left',   format: (v, row) => <Link to={`/players/${row.player_id}`} className="player-link">{formatPlayerName(v)}</Link> },
  { key: 'min_on',         label: 'Min On',  align: 'right',  format: (v) => v?.toFixed(0) ?? '—' },
  { key: 'net_rating_on',  label: 'On NET',  align: 'right',  format: (v) => fmtSigned(v) },
  { key: 'net_rating_off', label: 'Off NET', align: 'right',  format: (v) => fmtSigned(v) },
  { key: 'net_swing',      label: 'Swing',   align: 'right',  format: (v) => fmtSigned(v) },
]

const DEFAULT_ONOFF_MIN = 100  // filter out noise from tiny-sample players

function OnOffView({ data, tricode = 'ATL' }) {
  const [minMin, setMinMin] = useState(DEFAULT_ONOFF_MIN)
  // Nov 19: initial sort by Min On (total on-court minutes) so the
  // table lands on rotation players first. Users can click any
  // column header to re-sort.
  const [sortKey, setSortKey] = useState('min_on')
  const [sortDir, setSortDir] = useState('desc')

  // Hooks must run in the same order on every render, so compute rows
  // BEFORE the early return. Treat null data as an empty player list.
  const rows = useMemo(() => {
    if (!data) return []
    const filtered = (data.players || []).filter((p) => (p.min_on ?? 0) >= minMin)
    return [...filtered].sort(sortCompare(sortKey, sortDir))
  }, [data, minMin, sortKey, sortDir])

  if (!data) {
    return <TableEmpty msg="On/Off data isn't available yet. It'll appear after the next pipeline refresh." />
  }

  return (
    <>
      <div className="lineups-header">
        <h2>On/Off Splits</h2>
        <p className="lineups-sub">
          How the {tricode} score and defend with each player on court vs. off.
          <strong> Swing</strong> is the player's impact — how much the team's
          Net Rating changes when they're on the floor. Big positive Swing = team
          is meaningfully better with them playing.
        </p>
        <FilterBar
          options={[0, 100, 250, 500, 1000]}
          value={minMin}
          onChange={setMinMin}
          label="Minimum minutes on court:"
          count={`${rows.length} of ${data.players?.length ?? 0} players`}
        />
      </div>

      <SortableTable
        cols={ONOFF_COLS}
        rows={rows}
        sortKey={sortKey}
        sortDir={sortDir}
        onSort={(k) => toggleSortHandler(k, sortKey, setSortKey, setSortDir, 'player_name')}
        rowKey={(r) => r.player_id}
        cellClass={(row, col) => {
          // Color-code the On NET and Swing columns by sign
          if (col.key !== 'net_swing' && col.key !== 'net_rating_on') return ''
          const v = row[col.key]
          if (v > 0) return 'net-good'
          if (v < 0) return 'net-bad'
          return ''
        }}
      />
    </>
  )
}

/* ─── 5-Man view (unchanged logic, factored into a subcomponent) ── */

const FIVE_MAN_COLS = [
  { key: 'group_name', label: 'Lineup',  align: 'left',   format: (v) => v },
  { key: 'min',        label: 'MIN',     align: 'right',  format: (v) => v?.toFixed(0) ?? '—' },
  { key: 'off_rating', label: 'OFF',     align: 'right',  format: (v) => v?.toFixed(1) ?? '—' },
  { key: 'def_rating', label: 'DEF',     align: 'right',  format: (v) => v?.toFixed(1) ?? '—' },
  { key: 'net_rating', label: 'NET',     align: 'right',  format: (v) => fmtSigned(v) },
  { key: 'ts_pct',     label: 'TS%',     align: 'right',  format: (v) => fmtPct(v) },
  { key: 'efg_pct',    label: 'eFG%',    align: 'right',  format: (v) => fmtPct(v) },
  { key: 'fg3_pct',    label: '3P%',     align: 'right',  format: (v) => fmtPct(v) },
]

// Smaller group sizes = more total combos but each sees less floor time,
// so the default minimum minutes drops as the group gets smaller. Users can
// still override via the filter bar.
const DEFAULT_MIN_BY_GROUP = { 5: 20, 4: 30, 3: 50, 2: 100 }

function GroupManView({ data, groupSize, tricode = 'ATL' }) {
  const defaultMin = DEFAULT_MIN_BY_GROUP[groupSize] ?? 20
  const [minMin, setMinMin] = useState(defaultMin)
  // Nov 19: initial sort by MIN (total minutes the lineup has played)
  // so the table lands on the most-used groups first. Users can click
  // any column header to re-sort.
  const [sortKey, setSortKey] = useState('min')
  const [sortDir, setSortDir] = useState('desc')

  // Hooks must run in the same order on every render, so compute rows
  // BEFORE the early return. Treat null data as an empty lineup list.
  const rows = useMemo(() => {
    if (!data) return []
    const filtered = (data.lineups || []).filter((l) => (l.min ?? 0) >= minMin)
    return [...filtered].sort(sortCompare(sortKey, sortDir))
  }, [data, minMin, sortKey, sortDir])

  if (!data) {
    return <TableEmpty msg={`${groupSize}-Man lineup data isn't available yet. It'll appear after the next pipeline refresh.`} />
  }

  return (
    <>
      <div className="lineups-header">
        <h2>{groupSize}-Man Lineups</h2>
        <p className="lineups-sub">
          Every {tricode} {groupSize}-man group that's played together this season,
          sorted by total minutes played. Click any column header to re-sort.
          Change the minimum minutes to see more or fewer lineups.
        </p>
        <FilterBar
          options={filterOptionsFor(groupSize)}
          value={minMin}
          onChange={setMinMin}
          label="Minimum minutes:"
          count={`${rows.length} of ${data.lineups?.length ?? 0} lineups`}
        />
      </div>

      <SortableTable
        cols={FIVE_MAN_COLS}
        rows={rows}
        sortKey={sortKey}
        sortDir={sortDir}
        onSort={(k) => toggleSortHandler(k, sortKey, setSortKey, setSortDir, 'group_name')}
        rowKey={(r) => r.group_id}
        cellClass={(row, col) => {
          if (col.key !== 'net_rating') return ''
          if (row.net_rating > 0) return 'net-good'
          if (row.net_rating < 0) return 'net-bad'
          return ''
        }}
      />
    </>
  )
}

// Filter options shift with group size. 2-man combos play more minutes
// together on average than 5-man lockdown groups, so the high end stretches.
function filterOptionsFor(groupSize) {
  if (groupSize === 2) return [0, 50, 100, 200, 500]
  if (groupSize === 3) return [0, 20, 50, 100, 200]
  if (groupSize === 4) return [0, 20, 50, 100, 200]
  return [0, 10, 20, 50, 100]
}


/* ─── Clutch view ────────────────────────────────────────────────
   Phase 2 ship 2 of claude/pbp-pipeline-plan.md. Reads
   /lineup_clutch-<SEASON>.json (produced by
   pipeline/transform_pbp_lineups.py by walking every Final game's PBP,
   reconstructing 5-man lineup state via substitution events, and
   filtering to the NBA-standard clutch window — period >= 4, clock
   <= 5:00, |margin_before_event| <= 5). Only clutch stretches are
   accumulated; a lineup that never played clutch doesn't appear here.
*/
const CLUTCH_COLS = [
  { key: 'group_name',  label: 'Lineup',  align: 'left',   format: (v) => v },
  { key: 'min',         label: 'MIN',     align: 'right',  format: (v) => v?.toFixed(1) ?? '—' },
  { key: 'off_rating',  label: 'OFF',     align: 'right',  format: (v) => v?.toFixed(1) ?? '—' },
  { key: 'def_rating',  label: 'DEF',     align: 'right',  format: (v) => v?.toFixed(1) ?? '—' },
  { key: 'net_rating',  label: 'NET',     align: 'right',  format: (v) => fmtSigned(v) },
  { key: 'pace',        label: 'Pace',    align: 'right',  format: (v) => v?.toFixed(1) ?? '—' },
  { key: 'plus_minus',  label: '+/-',     align: 'right',  format: (v) => fmtSigned(v) },
]

const DEFAULT_CLUTCH_MIN = 1.0  // 1 clutch MIN matches the pipeline's
                                // qualified flag threshold; good default.

function ClutchView({ data, tricode = 'ATL' }) {
  const [minMin, setMinMin] = useState(DEFAULT_CLUTCH_MIN)
  const [sortKey, setSortKey] = useState('min')
  const [sortDir, setSortDir] = useState('desc')

  // Normalize the pipeline's shape to match what SortableTable + the
  // existing column config expects. The clutch file uses field names
  // off_rtg / def_rtg / net_rtg / lineup_id and a names array; adapt
  // on the fly so the table reuses the sortCompare/toggleSortHandler
  // pattern the other views already use.
  const rows = useMemo(() => {
    if (!data?.lineups) return []
    const normalized = data.lineups.map((l) => ({
      group_id: l.lineup_id,
      group_name: (l.names || []).join(' · '),
      player_ids: l.player_ids,
      min: l.min,
      off_rating: l.off_rtg,
      def_rating: l.def_rtg,
      net_rating: l.net_rtg,
      pace: l.pace,
      plus_minus: l.plus_minus,
      qualified: l.qualified,
    }))
    const filtered = normalized.filter((l) => (l.min ?? 0) >= minMin)
    return [...filtered].sort(sortCompare(sortKey, sortDir))
  }, [data, minMin, sortKey, sortDir])

  if (!data) {
    return <TableEmpty msg={`Clutch lineup data isn't available yet. It'll appear after the next pipeline refresh.`} />
  }
  if (!data.lineups || data.lineups.length === 0) {
    return <TableEmpty msg={`No clutch lineup data for ${tricode} yet this season.`} />
  }

  return (
    <>
      <div className="lineups-header">
        <h2>Clutch 5-Man Lineups</h2>
        <p className="lineups-sub">
          Every {tricode} 5-man group that's shared the floor during clutch
          time, sorted by total clutch minutes. <strong>Clutch</strong> is
          the NBA-standard definition: last 5:00 of Q4 or OT with margin
          within 5 points. Possession rates (OFF / DEF / Pace) are derived
          from the Basketball-Reference formula on PBP events.
        </p>
        <FilterBar
          options={[0, 0.5, 1, 2, 5]}
          value={minMin}
          onChange={setMinMin}
          label="Minimum clutch minutes:"
          count={`${rows.length} of ${data.lineups.length} lineups`}
        />
      </div>

      <SortableTable
        cols={CLUTCH_COLS}
        rows={rows}
        sortKey={sortKey}
        sortDir={sortDir}
        onSort={(k) => toggleSortHandler(k, sortKey, setSortKey, setSortDir, 'group_name')}
        rowKey={(r) => r.group_id}
        rowClass={(row) => row.qualified ? '' : 'lineups-row-unqualified'}
        cellClass={(row, col) => {
          if (col.key === 'net_rating' || col.key === 'plus_minus') {
            const v = row[col.key]
            if (v > 0) return 'net-good'
            if (v < 0) return 'net-bad'
          }
          return ''
        }}
      />
    </>
  )
}

/* ─── Shared components ─────────────────────────────────────────── */

function FilterBar({ options, value, onChange, label, count }) {
  return (
    <div className="lineups-filter">
      <span className="lineups-filter-label">{label}</span>
      {options.map((n) => (
        <button
          key={n}
          type="button"
          className={`lineups-min-btn ${value === n ? 'active' : ''}`}
          onClick={() => onChange(n)}
        >
          {n === 0 ? 'Show all' : `${n} min`}
        </button>
      ))}
      <span className="lineups-count">{count}</span>
    </div>
  )
}

function SortableTable({ cols, rows, sortKey, sortDir, onSort, rowKey, cellClass, rowClass }) {
  return (
    <div className="lineups-table-wrap">
      <table className="lineups-table">
        <thead>
          <tr>
            <th className="lineups-th lineups-col-rank">#</th>
            {cols.map((c) => (
              <th
                key={c.key}
                className={`lineups-th lineups-th-${c.align} ${sortKey === c.key ? 'sorted' : ''}`}
                onClick={() => onSort(c.key)}
              >
                {c.label}
                {sortKey === c.key && (
                  <span className="lineups-sort-arrow">
                    {sortDir === 'asc' ? ' ▲' : ' ▼'}
                  </span>
                )}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 ? (
            <tr>
              <td colSpan={cols.length + 1} className="lineups-empty-row">
                Nothing meets the current filter.
              </td>
            </tr>
          ) : (
            rows.map((row, i) => (
              <tr key={rowKey(row)} className={rowClass ? rowClass(row) : ''}>
                <td className="lineups-td lineups-col-rank">{i + 1}</td>
                {cols.map((c) => (
                  <td
                    key={c.key}
                    className={`lineups-td lineups-td-${c.align} ${cellClass ? cellClass(row, c) : ''}`}
                  >
                    {c.format(row[c.key], row)}
                  </td>
                ))}
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  )
}

function TableEmpty({ msg }) {
  return (
    <div className="lineups-empty">
      <p>{msg}</p>
    </div>
  )
}

/* ─── Helpers ───────────────────────────────────────────────────── */

function fmtPct(v) {
  if (v == null) return '—'
  return `${(v * 100).toFixed(1)}%`
}

function fmtSigned(v) {
  if (v == null) return '—'
  return `${v > 0 ? '+' : ''}${v.toFixed(1)}`
}

/** NBA.com returns "Last, First" — flip to "First Last" for readability. */
function formatPlayerName(v) {
  if (!v) return '—'
  const parts = v.split(',').map((s) => s.trim())
  if (parts.length === 2) return `${parts[1]} ${parts[0]}`
  return v
}

function sortCompare(key, dir) {
  return (a, b) => {
    const av = a[key]
    const bv = b[key]
    if (typeof av === 'string' || typeof bv === 'string') {
      return dir === 'asc'
        ? String(av).localeCompare(String(bv))
        : String(bv).localeCompare(String(av))
    }
    if (av == null && bv == null) return 0
    if (av == null) return 1
    if (bv == null) return -1
    return dir === 'asc' ? av - bv : bv - av
  }
}

function toggleSortHandler(key, curKey, setKey, setDir, stringCol) {
  if (curKey === key) {
    setDir((d) => (d === 'asc' ? 'desc' : 'asc'))
  } else {
    setKey(key)
    setDir(key === stringCol ? 'asc' : 'desc')
  }
}
