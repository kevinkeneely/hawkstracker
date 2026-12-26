import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { TEAM_ID_TO_TRICODE } from '../lib/teamIds'

/**
 * SplitsPage — league-wide per-quarter splits at /splits.
 *
 * Phase 2 Ship 4 UI (Dec 25, 2026). Shows a 30-team × 5-period table
 * (Q1 / Q2 / Q3 / Q4 / OT). User picks ONE stat at a time via a chip row;
 * default is NET. "Show Four Factors" toggle below the main chips reveals
 * eFG / TOV / OREB / FTR options.
 *
 * NET cells render with the rank-colored pill treatment (.ts-value-good /
 * -mid / -bad) plus a small rank badge (#4 of 30 within THAT quarter) so
 * cross-quarter rank movement pops. Other stats render as pills without
 * the rank badge (ranks for OFF/DEF/Pace/Four Factors aren't computed in
 * the pipeline — adding them is a cheap follow-up if useful).
 *
 * Clicking a team name routes to /{tricode}/splits for the team's full
 * detail view.
 *
 * Reads app/public/team_quarters-<SEASON>.json. Graceful fallback when
 * the file is missing (future unsupported seasons) — renders an empty state.
 */
const QUARTERS = ['Q1', 'Q2', 'Q3', 'Q4', 'OT']

const BASIC_STATS = [
  { id: 'net_rtg', label: 'NET',  fmt: (v) => v == null ? '—' : (v > 0 ? '+' : '') + v.toFixed(1), direction: 'higher' },
  { id: 'off_rtg', label: 'OFF',  fmt: (v) => v == null ? '—' : v.toFixed(1), direction: 'higher' },
  { id: 'def_rtg', label: 'DEF',  fmt: (v) => v == null ? '—' : v.toFixed(1), direction: 'lower' },
  { id: 'pace',    label: 'Pace', fmt: (v) => v == null ? '—' : v.toFixed(1), direction: 'neutral' },
]
const SPLITS_SECTIONS = [
  { id: 'quarters',  label: 'Per-Quarter' },
  { id: 'clutch',    label: 'Clutch' },
  // Dec 26 PM: Event Sequences hidden from the UI — needs more work before
  // it's ready to surface (volume vs efficiency framing, PPP fix, etc.).
  // The code (SequencesLeagueView / TeamSequencesDetail + data pipeline)
  // stays wired; re-adding the entry below brings it back to the toggle.
  // { id: 'sequences', label: 'Event Sequences' },
]

const FACTOR_STATS = [
  { id: 'efg_pct',  label: 'eFG%',  fmt: (v) => v == null ? '—' : (v * 100).toFixed(1) + '%', direction: 'higher' },
  { id: 'tov_pct',  label: 'TOV%',  fmt: (v) => v == null ? '—' : (v * 100).toFixed(1) + '%', direction: 'lower' },
  { id: 'oreb_pct', label: 'OREB%', fmt: (v) => v == null ? '—' : (v * 100).toFixed(1) + '%', direction: 'higher' },
  { id: 'ftr',      label: 'FTR',   fmt: (v) => v == null ? '—' : v.toFixed(3), direction: 'higher' },
]

export default function SplitsPage({ season = '2026-27' }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [activeStat, setActiveStat] = useState('net_rtg')
  const [showFactors, setShowFactors] = useState(false)
  // Sort state: which column drives the row order. Default Q1 desc (so
  // the "best Q1 teams" headline the table). Clicking any period header
  // toggles direction; clicking a different header resets to desc.
  // sortBy: 'TOTAL' for the season-NET column, otherwise a period id (Q1..OT)
  const [sortBy, setSortBy] = useState('TOTAL')
  const [sortDir, setSortDir] = useState('desc')
  // Official NBA.com season team stats, keyed by team id as string.
  // Null while loading or if the file is unavailable.
  const [leagueTotals, setLeagueTotals] = useState(null)
  // Sub-tab state — Per-Quarter | Clutch | Event Sequences.
  // Lazy initializer reads ?section= from URL so the tab is bookmarkable.
  const [section, setSection] = useState(() => {
    if (typeof window === 'undefined') return 'quarters'
    const q = new URLSearchParams(window.location.search).get('section')
    return SPLITS_SECTIONS.some(s => s.id === q) ? q : 'quarters'
  })
  // Clutch data (loaded lazily when the Clutch sub-tab is visited).
  const [clutchData, setClutchData] = useState(null)
  const [clutchError, setClutchError] = useState(null)
  const [seqData, setSeqData] = useState(null)
  const [seqError, setSeqError] = useState(null)

  useEffect(() => {
    if (!season) return
    let cancelled = false
    setData(null); setError(null); setLeagueTotals(null)
    // Fetch both the quarter splits (PBP-derived) and the official
    // league team stats (NBA.com totals) in parallel. The NET total
    // column on this page reads the OFFICIAL value from league_team_stats
    // — matches the Team Stats dashboard, Efficiency Map tooltip, and the
    // rest of the site. The per-quarter columns stay PBP-derived because
    // NBA.com doesn't publish per-quarter ratings.
    Promise.all([
      fetch(`/team_quarters-${season}.json`).then(async (r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        const text = await r.text()
        try { return JSON.parse(text) } catch { throw new Error('NOT_JSON') }
      }),
      fetch(`/league_team_stats-${season}.json`).then(async (r) => {
        if (!r.ok) return null  // graceful — total column falls back to PBP-derived
        try { return JSON.parse(await r.text()) } catch { return null }
      }),
    ])
      .then(([q, lts]) => {
        if (cancelled) return
        setData(q)
        if (lts?.teams) {
          const map = {}
          for (const t of lts.teams) map[String(t.id)] = t
          setLeagueTotals(map)
        }
      })
      .catch((e) => { if (!cancelled) setError(e.message) })
    return () => { cancelled = true }
  }, [season])

  // Lazy-load clutch data on first visit to the Clutch sub-tab, or when
  // the season changes. Gracefully falls back to an error message if the
  // file isn't available for this season.
  useEffect(() => {
    if (section !== 'clutch' || !season || clutchData) return
    let cancelled = false
    fetch(`/team_clutch-${season}.json`)
      .then(async (r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        return JSON.parse(await r.text())
      })
      .then((d) => { if (!cancelled) setClutchData(d) })
      .catch((e) => { if (!cancelled) setClutchError(e.message) })
    return () => { cancelled = true }
  }, [section, season, clutchData])

  useEffect(() => {
    if (section !== 'sequences' || !season || seqData) return
    let cancelled = false
    fetch(`/team_sequences-${season}.json`)
      .then(async (r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        return JSON.parse(await r.text())
      })
      .then((d) => { if (!cancelled) setSeqData(d) })
      .catch((e) => { if (!cancelled) setSeqError(e.message) })
    return () => { cancelled = true }
  }, [section, season, seqData])

  // Season totals: prefer the OFFICIAL NBA.com net_rating from
  // league_team_stats so this column matches the Team Stats dashboard
  // and the rest of the site. Fall back to PBP-derived sums (same
  // formula as the per-quarter cells) only if league_team_stats isn't
  // available — the numbers differ by ~0.2-0.4 from the official figures
  // because PBP possession counts and rebound O/D attribution don't
  // match NBA.com's summary endpoint exactly.
  const totals = useMemo(() => {
    if (!data?.teams) return {}
    const out = {}
    for (const [tid, team] of Object.entries(data.teams)) {
      const official = leagueTotals?.[tid]
      if (official && official.net_rating != null) {
        out[tid] = {
          off_rtg: official.off_rating,
          def_rtg: official.def_rating,
          net_rtg: official.net_rating,
        }
      } else {
        // PBP fallback — same math as before
        let pf = 0, pa = 0, po = 0, pd = 0
        for (const q of QUARTERS) {
          const e = team.quarters[q]
          if (!e) continue
          pf += e.pts_for || 0
          pa += e.pts_against || 0
          po += e.poss_off || 0
          pd += e.poss_def || 0
        }
        const off = po > 0 ? (pf / po) * 100 : null
        const def = pd > 0 ? (pa / pd) * 100 : null
        const net = (off != null && def != null) ? off - def : null
        out[tid] = { off_rtg: off, def_rtg: def, net_rtg: net }
      }
    }
    // Rank by net desc (1 = best)
    const ranked = Object.entries(out)
      .filter(([, v]) => v.net_rtg != null)
      .sort((a, b) => b[1].net_rtg - a[1].net_rtg)
    ranked.forEach(([tid], i) => { out[tid].rank = i + 1 })
    return out
  }, [data, leagueTotals])

  // Compute per-quarter league rank for the selected stat so non-NET
  // stats can also show a rank badge if we want to later. Only used for
  // the pill color right now (NET rank comes from the file directly).
  const ranks = useMemo(() => {
    if (!data?.teams) return {}
    const result = {}
    const statDef = [...BASIC_STATS, ...FACTOR_STATS].find((s) => s.id === activeStat)
    const asc = statDef?.direction === 'lower'   // lower=better → ascending sort for "best first"
    const neutral = statDef?.direction === 'neutral'
    for (const q of QUARTERS) {
      const entries = Object.entries(data.teams)
        .map(([tid, t]) => ({ tid, v: t.quarters[q]?.[activeStat] }))
        .filter((e) => e.v != null)
      entries.sort((a, b) => asc ? a.v - b.v : b.v - a.v)
      const map = {}
      entries.forEach((e, i) => { map[e.tid] = { rank: i + 1, total: entries.length } })
      result[q] = { map, neutral }
    }
    return result
  }, [data, activeStat])

  if (error) return (
    <section className="splits-page">
      <h2>Splits — Per-Quarter</h2>
      <p className="muted">Per-quarter splits aren't available for the {season} season.</p>
    </section>
  )
  if (!data) return (
    <section className="splits-page">
      <h2>Splits — Per-Quarter</h2>
      <p className="muted">Loading…</p>
    </section>
  )

  const statDef = [...BASIC_STATS, ...FACTOR_STATS].find((s) => s.id === activeStat)
  const sortedTeamIds = Object.keys(data.teams).sort((a, b) => {
    // Pull the sort key's value for each team. 'TOTAL' reads from the
    // computed season totals (always NET); period ids read the active stat
    // from that quarter's bucket. Nulls always sort last regardless of
    // direction.
    const pullValue = (tid) => {
      if (sortBy === 'TOTAL') return totals[tid]?.net_rtg
      return data.teams[tid].quarters[sortBy]?.[activeStat]
    }
    const av = pullValue(a)
    const bv = pullValue(b)
    if (av == null && bv == null) return 0
    if (av == null) return 1
    if (bv == null) return -1
    // "Best" direction accounts for stats where lower is better (DEF, TOV%).
    // Desc = best first; asc = worst first. When the stat's natural
    // direction is "lower is better", flip the comparison so desc still
    // means "best at top".
    const lowerIsBetter = sortBy === 'TOTAL' ? false : statDef?.direction === 'lower'
    if (sortDir === 'desc') {
      return lowerIsBetter ? av - bv : bv - av
    } else {
      return lowerIsBetter ? bv - av : av - bv
    }
  })

  // Header click handler — toggles direction if already on this column,
  // otherwise jumps to that column with desc (best first).
  const onHeaderClick = (q) => {
    if (sortBy === q) {
      setSortDir((d) => d === 'desc' ? 'asc' : 'desc')
    } else {
      setSortBy(q)
      setSortDir('desc')
    }
  }
  const sortArrow = (q) => {
    if (sortBy !== q) return ''
    return sortDir === 'desc' ? ' ▼' : ' ▲'
  }

  return (
    <section className="splits-page">
      <h2>Splits</h2>

      {/* Sub-tab nav — same pattern as Lineups page section toggle.
          URL ?section= stays in sync so the tab is bookmarkable. */}
      <div className="splits-section-toggle">
        {SPLITS_SECTIONS.map((sec) => (
          <button
            key={sec.id}
            type="button"
            className={`splits-section-btn ${section === sec.id ? 'active' : ''}`}
            onClick={() => {
              setSection(sec.id)
              const url = new URL(window.location.href)
              url.searchParams.set('section', sec.id)
              window.history.replaceState({}, '', url)
            }}
          >{sec.label}</button>
        ))}
      </div>

      {section === 'sequences' && (
        <SequencesLeagueView data={seqData} error={seqError} season={season} />
      )}

      {section === 'clutch' && (
        <ClutchLeagueView data={clutchData} error={clutchError} season={season} />
      )}

      {section === 'quarters' && <>
      <p className="muted splits-sub">
        How every team performs by quarter. Click a team for their full Four-Factors breakdown.
      </p>

      {/* Stat chip row */}
      <div className="splits-chip-row">
        {BASIC_STATS.map((s) => (
          <button
            key={s.id}
            type="button"
            className={`splits-chip ${activeStat === s.id ? 'active' : ''}`}
            onClick={() => setActiveStat(s.id)}
          >{s.label}</button>
        ))}
        <button
          type="button"
          className={`splits-chip splits-chip-toggle ${showFactors ? 'active' : ''}`}
          onClick={() => setShowFactors((v) => !v)}
        >{showFactors ? '− Hide Four Factors' : '+ Show Four Factors'}</button>
      </div>
      {showFactors && (
        <div className="splits-chip-row splits-chip-row-sub">
          {FACTOR_STATS.map((s) => (
            <button
              key={s.id}
              type="button"
              className={`splits-chip ${activeStat === s.id ? 'active' : ''}`}
              onClick={() => setActiveStat(s.id)}
            >{s.label}</button>
          ))}
        </div>
      )}

      {/* The main table */}
      <div className="table-wrap splits-table-wrap">
        <table className="splits-table">
          <thead>
            <tr>
              <th className="splits-team-col">Team</th>
              <th
                className={`splits-sortable splits-total-col ${sortBy === 'TOTAL' ? 'splits-sort-active' : ''}`}
                onClick={() => onHeaderClick('TOTAL')}
                title="Sort by season NET"
              >NET{sortArrow('TOTAL')}</th>
              {QUARTERS.map((q) => (
                <th
                  key={q}
                  className={`splits-sortable ${sortBy === q ? 'splits-sort-active' : ''}`}
                  onClick={() => onHeaderClick(q)}
                  title={`Sort by ${q}`}
                >{q}{sortArrow(q)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sortedTeamIds.map((tid) => {
              const team = data.teams[tid]
              const tri = TEAM_ID_TO_TRICODE[tid] || tid
              return (
                <tr key={tid}>
                  <td className="splits-team-col">
                    <Link to={`/${tri}/splits`} className="splits-team-link">
                      {tri}
                    </Link>
                  </td>
                  {(() => {
                    const tot = totals[tid]
                    const net = tot?.net_rtg
                    const signed = net == null ? '—' : (net > 0 ? '+' : '') + net.toFixed(1)
                    const pillClass = tot?.rank
                      ? rankClass(tot.rank, Object.values(totals).filter((v) => v.net_rtg != null).length)
                      : ''
                    return (
                      <td className="splits-total-col">
                        <span className={`splits-pill ${pillClass}`}>{signed}</span>
                        {tot?.rank && <span className="splits-rank-badge">#{tot.rank}</span>}
                      </td>
                    )
                  })()}
                  {QUARTERS.map((q) => {
                    const val = team.quarters[q]?.[activeStat]
                    const rankInfo = ranks[q]?.map[tid]
                    const neutral = ranks[q]?.neutral
                    const pillClass = neutral ? 'ts-value-mid' : rankClass(rankInfo?.rank, rankInfo?.total)
                    const showRankBadge = activeStat === 'net_rtg' && rankInfo
                    return (
                      <td key={q}>
                        <span className={`splits-pill ${pillClass}`}>{statDef.fmt(val)}</span>
                        {showRankBadge && (
                          <span className="splits-rank-badge">#{rankInfo.rank}</span>
                        )}
                      </td>
                    )
                  })}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      </>}
    </section>
  )
}

// ────────────────────────────────────────────────────────────────────
// Clutch sub-view: 30-team league table with clutch NET / OFF / DEF /
// Pace / W-L columns. Same table styling as per-quarter; sort state
// local to this component so switching sub-tabs doesn't collide.
function ClutchLeagueView({ data, error, season }) {
  const [sortBy, setSortBy] = useState('net_rtg')
  const [sortDir, setSortDir] = useState('desc')

  // Stats shown as table columns. direction drives rank color: higher
  // better (green at top) vs lower better (DEF). W-L shown as text
  // without ranking.
  const COLS = [
    { id: 'net_rtg', label: 'NET',  fmt: (v) => v == null ? '—' : (v > 0 ? '+' : '') + v.toFixed(1), direction: 'higher' },
    { id: 'off_rtg', label: 'OFF',  fmt: (v) => v == null ? '—' : v.toFixed(1),                     direction: 'higher' },
    { id: 'def_rtg', label: 'DEF',  fmt: (v) => v == null ? '—' : v.toFixed(1),                     direction: 'lower' },
    { id: 'pace',    label: 'Pace', fmt: (v) => v == null ? '—' : v.toFixed(1),                     direction: 'neutral' },
    { id: 'record',  label: 'W-L',  fmt: (t) => `${t.clutch_wins}-${t.clutch_losses}`,              direction: 'none' },
  ]

  // Per-column ranks across the league. {colId: Map<team_id, {rank, total}>}
  const ranks = useMemo(() => {
    if (!data?.teams) return {}
    const out = {}
    for (const col of COLS) {
      if (col.direction === 'none' || col.direction === 'neutral') continue
      const entries = Object.entries(data.teams)
        .map(([tid, t]) => ({ tid, v: t[col.id] }))
        .filter((e) => e.v != null)
      entries.sort((a, b) => col.direction === 'lower' ? a.v - b.v : b.v - a.v)
      const map = {}
      entries.forEach((e, i) => { map[e.tid] = { rank: i + 1, total: entries.length } })
      out[col.id] = map
    }
    return out
  }, [data])

  if (error) return <p className="muted">Clutch stats aren't available for the {season} season.</p>
  if (!data) return <p className="muted">Loading clutch stats…</p>

  const sortedTeamIds = Object.keys(data.teams).sort((a, b) => {
    const ta = data.teams[a], tb = data.teams[b]
    if (sortBy === 'record') {
      const av = ta.clutch_wins - ta.clutch_losses
      const bv = tb.clutch_wins - tb.clutch_losses
      return sortDir === 'desc' ? bv - av : av - bv
    }
    const av = ta[sortBy], bv = tb[sortBy]
    if (av == null && bv == null) return 0
    if (av == null) return 1
    if (bv == null) return -1
    const col = COLS.find((c) => c.id === sortBy)
    const lowerIsBetter = col?.direction === 'lower'
    if (sortDir === 'desc') return lowerIsBetter ? av - bv : bv - av
    return lowerIsBetter ? bv - av : av - bv
  })

  const onHeaderClick = (id) => {
    if (sortBy === id) setSortDir((d) => d === 'desc' ? 'asc' : 'desc')
    else { setSortBy(id); setSortDir('desc') }
  }
  const sortArrow = (id) => sortBy !== id ? '' : (sortDir === 'desc' ? ' ▼' : ' ▲')

  return (
    <>
      <p className="muted splits-sub">
        NBA-standard clutch (last 5:00 of Q4/OT, margin ≤ 5). Click a team for their full clutch breakdown on the team home page.
      </p>
      <div className="table-wrap splits-table-wrap">
        <table className="splits-table">
          <thead>
            <tr>
              <th className="splits-team-col">Team</th>
              {COLS.map((c) => (
                <th
                  key={c.id}
                  className={`splits-sortable ${sortBy === c.id ? 'splits-sort-active' : ''}`}
                  onClick={() => onHeaderClick(c.id)}
                  title={`Sort by ${c.label}`}
                >{c.label}{sortArrow(c.id)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sortedTeamIds.map((tid) => {
              const team = data.teams[tid]
              const tri = TEAM_ID_TO_TRICODE[tid] || tid
              return (
                <tr key={tid}>
                  <td className="splits-team-col">
                    <Link to={`/${tri}`} className="splits-team-link">{tri}</Link>
                  </td>
                  {COLS.map((c) => {
                    const val = c.id === 'record' ? team : team[c.id]
                    const rankInfo = ranks[c.id]?.[tid]
                    const pillClass = c.direction === 'none'
                      ? ''
                      : c.direction === 'neutral'
                        ? 'ts-value-mid'
                        : rankClass(rankInfo?.rank, rankInfo?.total)
                    return (
                      <td key={c.id}>
                        <span className={`splits-pill ${pillClass}`}>{c.fmt(val)}</span>
                        {rankInfo && (
                          <span className="splits-rank-badge">#{rankInfo.rank}</span>
                        )}
                      </td>
                    )
                  })}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </>
  )
}

// Rank thresholds scale with the pool size (not everyone has OT data, etc.).
// Top third → good (green), bottom third → bad (red), middle → mid (gray).
function rankClass(rank, total) {
  if (!rank || !total) return ''
  const pct = rank / total
  if (pct <= 0.33) return 'ts-value-good'
  if (pct >= 0.67) return 'ts-value-bad'
  return 'ts-value-mid'
}

// ────────────────────────────────────────────────────────────────────
// Event Sequences league view — Option C "dashboard grid": every team
// gets 12 rank pills in a row (6 chain types × offense/defense), so you
// can scan the whole league's strengths and weaknesses at a glance
// without picking a chain first. Each pill shows the team's league rank
// for that chain/side, colored green (top third) / gray (mid) / red
// (bottom third) using the same rankClass helper the rest of the splits
// pages use.
const SEQ_CHAINS = [
  { id: 'paint',              label: 'PAINT',  short: 'Paint' },
  { id: 'fast_break',         label: 'FB',     short: 'Fast Break' },
  { id: 'transition_livetov', label: 'TRAN',   short: 'Transition' },
  { id: 'second_chance',      label: '2ND',    short: 'Second Chance' },
  { id: 'off_turnovers',      label: 'TOV',    short: 'Off Turnovers' },
  { id: 'and_ones',           label: 'AND1',   short: 'And-Ones' },
]

function SequencesLeagueView({ data, error, season }) {
  const [sortBy, setSortBy] = useState({ side: 'offense', chainId: 'paint' })
  // rankMode: 'volume' = pts/g rank (how MUCH you score this way)
  //           'efficiency' = FG% rank (how WELL you score when attempting).
  // Some chains (off_turnovers, and_ones) don't have FG% tracked in the
  // pipeline, so their cells show "—" in efficiency mode.
  const [rankMode, setRankMode] = useState('volume')
  const rankField = rankMode === 'volume' ? 'pts_rank' : 'fg_rank'

  if (error) return <p className="muted">Event-sequence stats aren\'t available for the {season} season.</p>
  if (!data) return <p className="muted">Loading event-sequence stats…</p>

  const teams = Object.entries(data.teams).map(([tid, t]) => ({ tid, t }))
  // Sort by the chosen (side, chain) pts_rank. Ranks are already in the
  // file — 1 = best for both offense and defense (defense ranks are
  // pre-inverted in the pipeline), so a straight ascending sort puts the
  // best teams first.
  teams.sort((a, b) => {
    const ar = a.t[sortBy.side][sortBy.chainId]?.[rankField] ?? 99
    const br = b.t[sortBy.side][sortBy.chainId]?.[rankField] ?? 99
    return ar - br
  })

  const onHeaderClick = (side, chainId) => {
    setSortBy({ side, chainId })
  }

  return (
    <>
      <p className="muted splits-sub">
        League-wide rank for each team across 6 chain types on both offense (scoring this way) and defense (allowing this way). Click any header to sort by that column.
      </p>
      <div className="seq-rank-toggle">
        <span className="seq-rank-toggle-label">Rank by:</span>
        <button
          type="button"
          className={`splits-chip ${rankMode === 'volume' ? 'active' : ''}`}
          onClick={() => setRankMode('volume')}
        >Volume (pts/g)</button>
        <button
          type="button"
          className={`splits-chip ${rankMode === 'efficiency' ? 'active' : ''}`}
          onClick={() => setRankMode('efficiency')}
        >Efficiency (FG%)</button>
        <span className="seq-rank-toggle-hint">
          {rankMode === 'volume'
            ? 'Who scores the most / allows the most in each situation (pace-driven).'
            : 'Who\'s most efficient when the situation arises. Off TOs and And-Ones have no FG% to rank.'}
        </span>
      </div>
      <div className="table-wrap splits-table-wrap">
        <table className="splits-table seq-dashboard">
          <thead>
            <tr>
              <th rowSpan="2" className="splits-team-col">Team</th>
              <th colSpan="6" className="seq-side-header seq-side-offense">OFFENSE</th>
              <th colSpan="6" className="seq-side-header seq-side-defense">DEFENSE</th>
            </tr>
            <tr>
              {SEQ_CHAINS.map((c) => (
                <th
                  key={`off-${c.id}`}
                  className={`splits-sortable ${sortBy.side === 'offense' && sortBy.chainId === c.id ? 'splits-sort-active' : ''}`}
                  onClick={() => onHeaderClick('offense', c.id)}
                  title={`Sort by offensive ${c.short}`}
                >{c.label}</th>
              ))}
              {SEQ_CHAINS.map((c, i) => (
                <th
                  key={`def-${c.id}`}
                  className={`splits-sortable ${i === 0 ? 'seq-def-first' : ''} ${sortBy.side === 'defense' && sortBy.chainId === c.id ? 'splits-sort-active' : ''}`}
                  onClick={() => onHeaderClick('defense', c.id)}
                  title={`Sort by defensive ${c.short}`}
                >{c.label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {teams.map(({ tid, t }) => {
              const tri = TEAM_ID_TO_TRICODE[tid] || tid
              return (
                <tr key={tid}>
                  <td className="splits-team-col">
                    <Link to={`/${tri}/splits?section=sequences`} className="splits-team-link">{tri}</Link>
                  </td>
                  {SEQ_CHAINS.map((c) => {
                    const r = t.offense[c.id]?.[rankField]
                    return (
                      <td key={`off-${c.id}`}>
                        <span className={`splits-pill ${rankClass(r, 30)}`}>{r ? `#${r}` : '—'}</span>
                      </td>
                    )
                  })}
                  {SEQ_CHAINS.map((c, i) => {
                    const r = t.defense[c.id]?.[rankField]
                    return (
                      <td key={`def-${c.id}`} className={i === 0 ? 'seq-def-first' : ''}>
                        <span className={`splits-pill ${rankClass(r, 30)}`}>{r ? `#${r}` : '—'}</span>
                      </td>
                    )
                  })}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <p className="muted splits-footer">
        {rankMode === 'volume'
          ? 'Rank by points per game in each chain. Offense #1 = scores the most; Defense #1 = allows the fewest. Tracks VOLUME — a fast-pace team can rank green across the board because they get more chances, not because they\'re efficient.'
          : 'Rank by field-goal percentage in each chain. Measures EFFICIENCY — how often a team converts when the situation arises. Off Turnovers and And-Ones have no FG% to rank.'}
        {' '}Green = top 10, gray = middle, red = bottom 10.
      </p>
    </>
  )
}
