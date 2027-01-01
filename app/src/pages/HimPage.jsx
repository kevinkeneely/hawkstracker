import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import InfoTip from '../components/InfoTip'
import TeamLogo from '../components/TeamLogo'
import PctileCell from '../components/PctileCell'
import { buildPercentileMap } from '../lib/pctileColor'
import CustomDropdown from '../components/CustomDropdown'
import { TRICODE_TO_TEAM_ID } from '../lib/teamIds'

/**
 * HIM — Hustle Impact Metric, league-wide leaderboard.
 *
 * Reads `/him-{season}.json` (produced by pipeline/build_him_ratings.py)
 * through the `himData` prop fetched in App.jsx alongside the other
 * per-season artifacts. HIM is a prior-informed, SPM-anchored, O/D-split,
 * leverage-weighted RAPM — see /methodology/him for the full writeup.
 *
 * Default sort: HIM total desc. All columns sortable via header clicks.
 * Styled to match the project's shared table conventions
 * (table-wrap > table.player-stats, SortableTh headers, col-player +
 * player-link + faded classes) — no inline styles, picks up theme via
 * the existing site CSS.
 */

// Column spec. `signed` renders +/- for positives (HIM/O-HIM/D-HIM).
// `decimals` is display rounding only (JSON stores unrounded values).
// Default sort direction is per-column: strings asc, numbers desc.
const COLUMNS = [
  { key: 'player_name',  label: 'Player', sortDir: 'asc'  },
  { key: 'team_tricode', label: 'Team',   sortDir: 'asc'  },
  { key: 'games_played', label: 'GP',     sortDir: 'desc', decimals: 0 },
  { key: 'mp_total',     label: 'MP',     sortDir: 'desc', decimals: 0 },
  { key: 'poss_total',   label: 'POSS',   sortDir: 'desc', decimals: 0 },
  { key: 'him_tot',      label: 'HIM',    sortDir: 'desc', decimals: 2, signed: true },
  { key: 'him_off',      label: 'O-HIM',  sortDir: 'desc', decimals: 2, signed: true },
  { key: 'him_def',      label: 'D-HIM',  sortDir: 'desc', decimals: 2, signed: true },
  { key: 'hWins',        label: 'hWins',  sortDir: 'desc', decimals: 1 },
]

// 30 NBA teams, alphabetical by tricode, plus an 'All teams' placeholder.
// Reused the same alphabetize convention TeamPicker + Insights pill row use.
// Qualifying threshold for percentile shading — players below this MP
// floor are still rendered (with values visible) but excluded from the
// pool that percentiles are computed against, and their shaded cells get
// the 'faded' hatched treatment to signal small-sample noise.
const MIN_MP_QUALIFY = 200

const TEAM_OPTIONS = [
  { value: '', label: 'All teams' },
  ...Object.keys(TRICODE_TO_TEAM_ID).sort().map((t) => ({ value: t, label: t })),
]

function fmt(val, col) {
  if (val === null || val === undefined || Number.isNaN(val)) return '—'
  if (typeof val !== 'number') return String(val)
  const dec = col.decimals ?? 2
  if (col.signed) {
    const abs = Math.abs(val).toFixed(dec)
    return val >= 0 ? `+${abs}` : `−${abs}`
  }
  return Number(val).toLocaleString(undefined, {
    maximumFractionDigits: dec,
    minimumFractionDigits: dec,
  })
}

function SortableTh({ k, label, activeKey, activeDir, onSort }) {
  const isActive = k === activeKey
  const arrow = isActive ? (activeDir === 'desc' ? ' ▼' : ' ▲') : ''
  return (
    <th
      className="sortable-th"
      onClick={() => onSort(k)}
      style={{ cursor: 'pointer', userSelect: 'none' }}
    >
      {label}{arrow}
    </th>
  )
}

export default function HimPage({ himData, season }) {
  const [sortKey, setSortKey] = useState('him_tot')
  const [sortDir, setSortDir] = useState('desc')
  const [teamFilter, setTeamFilter] = useState('')  // '' = all teams
  // Session 10: rotation-only toggle. Hides low-MP backup bigs (Paul Reed,
  // Queta, etc.) from the public top-10 by default. Threshold scales with
  // games played so it works consistently on a partial 2026-27 (~32 games)
  // or a full 2025-26 (82 games). 22 is a reasonable "~22 MPG rotation" bar.
  const [rotationOnly, setRotationOnly] = useState(true)
  const seasonGamesPlayed = useMemo(() => {
    if (!himData?.players?.length) return 32
    return himData.players.reduce((m, p) => Math.max(m, p.games_played ?? 0), 0) || 32
  }, [himData])
  const minMp = Math.round(22 * seasonGamesPlayed)

  const rows = useMemo(() => {
    if (!himData?.players) return []
    let r = himData.players
    if (teamFilter) r = r.filter((p) => p.team_tricode === teamFilter)
    if (rotationOnly) r = r.filter((p) => (p.mp_total ?? 0) >= minMp)
    r = [...r]
    r.sort((a, b) => {
      const av = a[sortKey]
      const bv = b[sortKey]
      if (av === null || av === undefined) return 1
      if (bv === null || bv === undefined) return -1
      if (typeof av === 'string' && typeof bv === 'string') {
        return sortDir === 'asc' ? av.localeCompare(bv) : bv.localeCompare(av)
      }
      return sortDir === 'asc' ? av - bv : bv - av
    })
    return r
  }, [himData, sortKey, sortDir, teamFilter, rotationOnly, minMp])

  // Percentiles for shaded columns (HIM / O-HIM / D-HIM / hWins), computed
  // over the full file's qualified players (MP >= MIN_MP_QUALIFY). Not over
  // the currently-filtered team — "percentile" means "where this player ranks
  // among qualifying NBA players", so the team filter can't change it.
  const pctileByPid = useMemo(() => {
    // Session 13 PM fix: compute percentiles over the FULL player pool
    // (N ~ 501) not the MIN_MP_QUALIFY-filtered subset (N ~ 346). Wider
    // pool + the new buildPercentileMap helper (floor + sole-top-gets-100)
    // kills the multiple-100 bug that pre-existed for rank-2 players and
    // matches EPM's convention of including low-minute players in the
    // percentile denominator. Display still shows only qualifying players
    // with the existing MP threshold (no UI change needed here).
    if (!himData?.players) return {}
    if (himData.players.length < 2) return {}
    const out = {}
    const fields = ['him_tot', 'him_off', 'him_def', 'hWins']
    for (const f of fields) {
      const m = buildPercentileMap(himData.players, (p) => p[f], { higherIsBetter: true })
      for (const [pid, pct] of m) {
        if (!out[pid]) out[pid] = {}
        out[pid][f] = pct
      }
    }
    return out
  }, [himData])


  function handleSort(key) {
    const col = COLUMNS.find((c) => c.key === key)
    if (!col) return
    if (key === sortKey) {
      setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'))
    } else {
      setSortKey(key)
      setSortDir(col.sortDir)
    }
  }

  if (!himData) {
    return (
      <div className="him-page">
        <h1>HIM — Hustle Impact Metric</h1>
        <p>Loading {season ?? ''} data…</p>
      </div>
    )
  }

  return (
    <div className="him-page">
      <header className="him-page-header">
        <h2>
          HIM — Hustle Impact Metric{' '}
          <InfoTip label="About HIM">
            <strong>HIM</strong> is per-100-possession impact: how many points
            a team is better per 100 possessions when a player is on the floor,
            after controlling for teammates and opponents. Split into O-HIM
            (offense) and D-HIM (defense). Anchored to a Bayesian prior built
            from last season's play, with high-leverage possessions (close
            games) weighted more heavily. <strong>hWins</strong> converts HIM
            into cumulative wins above replacement (replacement = −2.0 HIM).
            {' '}<Link to="/methodology/him">Read the full methodology →</Link>
          </InfoTip>
        </h2>
        <p className="him-page-sub">
          {season ?? himData.season} season • {rows.length.toLocaleString()} of {himData.players.length.toLocaleString()} players shown •
          Click a column header to sort.
        </p>
        <div className="him-filters" style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginTop: '0.5rem' }}>
          <label htmlFor="him-team-filter" style={{ fontSize: '0.9em', opacity: 0.8 }}>Filter by team:</label>
          <CustomDropdown
            value={teamFilter}
            onChange={setTeamFilter}
            options={TEAM_OPTIONS}
            placeholder="All teams"
            ariaLabel="Filter HIM leaderboard by team"
            searchable
            className="header-btn"
          />
          {teamFilter && (
            <button
              type="button"
              onClick={() => setTeamFilter('')}
              className="header-btn"
              style={{ fontSize: '0.85em' }}
            >
              Clear
            </button>
          )}
          <label style={{ fontSize: '0.9em', opacity: 0.8, marginLeft: '1rem', cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={rotationOnly}
              onChange={(e) => setRotationOnly(e.target.checked)}
              style={{ marginRight: '0.3rem', verticalAlign: 'middle' }}
            />
            Rotation only (≥{minMp} MP)
          </label>
        </div>
      </header>

      <div className="table-wrap">
        <table className="player-stats">
          <thead>
            <tr>
              <th>#</th>
              {COLUMNS.map((col) => (
                <SortableTh
                  key={col.key}
                  k={col.key}
                  label={col.label}
                  activeKey={sortKey}
                  activeDir={sortDir}
                  onSort={handleSort}
                />
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((p, i) => {
              // Qualified = enough MP that percentile shading is meaningful.
              // Unqualified rows still render values, but their HIM-column
              // cells get the shared `faded` class (hatched/muted) to signal
              // small-sample noise — same visual treatment PlayerStatsTable
              // uses for unqualified rows.
              const qualified = (p.mp_total ?? 0) >= MIN_MP_QUALIFY
              const rowClass = qualified ? '' : 'faded'
              return (
                <tr key={p.player_id} className={rowClass}>
                  <td>{i + 1}</td>
                  <td className="col-player">
                    <Link to={`/players/${p.player_id}`} className="player-link">
                      {p.player_name}
                    </Link>
                  </td>
                  <td className="col-team">
                    {p.team_tricode && p.team_tricode !== '?' ? (
                      <Link
                        to={`/${p.team_tricode}`}
                        className="player-link"
                        style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem' }}
                      >
                        <TeamLogo tricode={p.team_tricode} size={16} />
                        <span>{p.team_tricode}</span>
                      </Link>
                    ) : (
                      '—'
                    )}
                  </td>
                  <td>{fmt(p.games_played, COLUMNS[2])}</td>
                  <td>{fmt(p.mp_total,     COLUMNS[3])}</td>
                  <td>{fmt(p.poss_total,   COLUMNS[4])}</td>
                  <PctileCell
                    value={fmt(p.him_tot, COLUMNS[5])}
                    pctile={pctileByPid[p.player_id]?.him_tot ?? null}
                    faded={qualified ? '' : 'faded'}
                    showPctile
                  />
                  <PctileCell
                    value={fmt(p.him_off, COLUMNS[6])}
                    pctile={pctileByPid[p.player_id]?.him_off ?? null}
                    faded={qualified ? '' : 'faded'}
                    showPctile
                  />
                  <PctileCell
                    value={fmt(p.him_def, COLUMNS[7])}
                    pctile={pctileByPid[p.player_id]?.him_def ?? null}
                    faded={qualified ? '' : 'faded'}
                    showPctile
                  />
                  <PctileCell
                    value={fmt(p.hWins, COLUMNS[8])}
                    pctile={pctileByPid[p.player_id]?.hWins ?? null}
                    faded={qualified ? '' : 'faded'}
                    showPctile
                  />
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
