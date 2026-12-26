import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { TRICODE_TO_TEAM_ID } from '../lib/teamIds'

/**
 * TeamSplitsPage — team-scoped per-quarter splits at /{tricode}/splits.
 *
 * Phase 2 Ship 4 UI (Dec 25, 2026), team-detail view. Full Option Q stat
 * set: rows are 8 stats (NET/OFF/DEF/Pace/eFG/TOV/OREB/FTR), columns are
 * the 5 periods (Q1/Q2/Q3/Q4/OT). Reached by clicking a team on the
 * league-wide /splits page.
 *
 * NET row shows rank-colored pills + per-quarter league-rank badge.
 * OFF/DEF/Pace rows show plain values (ranks not computed in the pipeline
 * for these; if we want them later, parallel per-stat ranks in the JSON
 * are cheap to add).
 */
const QUARTERS = ['Q1', 'Q2', 'Q3', 'Q4', 'OT']

const SPLITS_SECTIONS = [
  { id: 'quarters',  label: 'Per-Quarter' },
  { id: 'clutch',    label: 'Clutch' },
  // Dec 26 PM: Event Sequences hidden from the UI — needs more work before
  // it's ready to surface (volume vs efficiency framing, PPP fix, etc.).
  // The code (SequencesLeagueView / TeamSequencesDetail + data pipeline)
  // stays wired; re-adding the entry below brings it back to the toggle.
  // { id: 'sequences', label: 'Event Sequences' },
]

const STAT_ROWS = [
  // direction: 'higher' = higher-is-better, 'lower' = lower-is-better
  // (DEF, TOV% — invert the rank scale), 'neutral' = no good/bad direction
  // (Pace — always mid-gray pill, but the rank badge still shows position).
  // seasonId: field name in league_team_stats-<SEASON>.json (NBA.com
  // official season totals). Differs from id only for FTR → fta_rate.
  { id: 'net_rtg',  seasonId: 'net_rating', label: 'NET',   fmt: (v) => v == null ? '—' : (v > 0 ? '+' : '') + v.toFixed(1), direction: 'higher' },
  { id: 'off_rtg',  seasonId: 'off_rating', label: 'OFF',   fmt: (v) => v == null ? '—' : v.toFixed(1),                     direction: 'higher' },
  { id: 'def_rtg',  seasonId: 'def_rating', label: 'DEF',   fmt: (v) => v == null ? '—' : v.toFixed(1),                     direction: 'lower' },
  { id: 'pace',     seasonId: 'pace',       label: 'Pace',  fmt: (v) => v == null ? '—' : v.toFixed(1),                     direction: 'neutral' },
  { id: 'efg_pct',  seasonId: 'efg_pct',    label: 'eFG%',  fmt: (v) => v == null ? '—' : (v * 100).toFixed(1) + '%',       direction: 'higher' },
  { id: 'tov_pct',  seasonId: 'tov_pct',    label: 'TOV%',  fmt: (v) => v == null ? '—' : (v * 100).toFixed(1) + '%',       direction: 'lower' },
  { id: 'oreb_pct', seasonId: 'oreb_pct',   label: 'OREB%', fmt: (v) => v == null ? '—' : (v * 100).toFixed(1) + '%',       direction: 'higher' },
  { id: 'ftr',      seasonId: 'fta_rate',   label: 'FTR',   fmt: (v) => v == null ? '—' : v.toFixed(3),                     direction: 'higher' },
]

export default function TeamSplitsPage({ season = '2026-27' }) {
  const { tricode } = useParams()
  const upper = (tricode || '').toUpperCase()
  const teamId = TRICODE_TO_TEAM_ID[upper]
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [section, setSection] = useState(() => {
    if (typeof window === 'undefined') return 'quarters'
    const q = new URLSearchParams(window.location.search).get('section')
    return SPLITS_SECTIONS.some(s => s.id === q) ? q : 'quarters'
  })
  const [clutchData, setClutchData] = useState(null)
  const [clutchError, setClutchError] = useState(null)
  const [seqData, setSeqData] = useState(null)
  const [seqError, setSeqError] = useState(null)
  // Official NBA.com season stats — powers the SEASON total column so
  // numbers match the Team Stats dashboard / league Splits page exactly
  // rather than drifting via PBP-derived sums.
  const [leagueTotals, setLeagueTotals] = useState(null)

  useEffect(() => {
    if (!season) return
    let cancelled = false
    setData(null); setError(null)
    Promise.all([
      fetch(`/team_quarters-${season}.json`).then(async (r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        const text = await r.text()
        try { return JSON.parse(text) } catch { throw new Error('NOT_JSON') }
      }),
      fetch(`/league_team_stats-${season}.json`).then(async (r) => {
        if (!r.ok) return null  // graceful — SEASON column falls back to PBP sums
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

  const team = data?.teams?.[String(teamId)]

  // Per-stat × per-quarter league rank, computed inline from the 30-team
  // dataset we already fetched. ranks[statId][quarter] = {map, neutral}.
  // Direction: higher→desc sort; lower→asc (lowest DEF = rank 1); neutral
  // still ranks but the UI uses a gray pill so there's no good/bad implication.
  const ranks = useMemo(() => {
    if (!data?.teams) return {}
    const out = {}
    for (const row of STAT_ROWS) {
      out[row.id] = {}
      for (const q of QUARTERS) {
        const entries = Object.entries(data.teams)
          .map(([tid, t]) => ({ tid, v: t.quarters?.[q]?.[row.id] }))
          .filter((e) => e.v != null)
        entries.sort((a, b) =>
          row.direction === 'lower' ? a.v - b.v : b.v - a.v
        )
        const map = {}
        entries.forEach((e, i) => { map[e.tid] = { rank: i + 1, total: entries.length } })
        out[row.id][q] = { map, neutral: row.direction === 'neutral' }
      }
    }
    return out
  }, [data])

  // Season-column ranks: for each stat row, compute this team's league
  // rank by that stat's season value (direction-aware). Separate from the
  // per-quarter ranks since SEASON reads from league_team_stats and
  // quarters read from team_quarters. Pace stays neutral (gray pill)
  // like it does in the per-quarter columns.
  const seasonRanks = useMemo(() => {
    if (!leagueTotals) return {}
    const out = {}
    for (const row of STAT_ROWS) {
      const entries = Object.entries(leagueTotals)
        .map(([tid, t]) => ({ tid, v: t[row.seasonId] }))
        .filter((e) => e.v != null)
      entries.sort((a, b) => row.direction === 'lower' ? a.v - b.v : b.v - a.v)
      const map = {}
      entries.forEach((e, i) => { map[e.tid] = { rank: i + 1, total: entries.length } })
      out[row.id] = { map, neutral: row.direction === 'neutral' }
    }
    return out
  }, [leagueTotals])

  if (!teamId) return (
    <section className="splits-page">
      <p className="muted">Unknown team: <code>{tricode}</code>.</p>
    </section>
  )
  if (error) return (
    <section className="splits-page">
      <h2>{upper} — Per-Quarter Splits</h2>
      <p className="muted">Per-quarter splits aren't available for the {season} season.</p>
    </section>
  )
  if (!data || !team) return (
    <section className="splits-page">
      <h2>{upper} — Per-Quarter Splits</h2>
      <p className="muted">Loading…</p>
    </section>
  )

  const onSectionClick = (id) => {
    setSection(id)
    const url = new URL(window.location.href)
    url.searchParams.set('section', id)
    window.history.replaceState({}, '', url)
  }

  return (
    <section className="splits-page">
      <div className="splits-breadcrumb">
        <Link to={`/splits?section=${section}`} className="splits-back-link">← Back to all teams</Link>
      </div>
      <h2>{upper} — Splits</h2>

      <div className="splits-section-toggle">
        {SPLITS_SECTIONS.map((sec) => (
          <button
            key={sec.id}
            type="button"
            className={`splits-section-btn ${section === sec.id ? 'active' : ''}`}
            onClick={() => onSectionClick(sec.id)}
          >{sec.label}</button>
        ))}
      </div>

      {section === 'sequences' && (
        <TeamSequencesDetail tricode={upper} teamId={teamId} data={seqData} error={seqError} season={season} />
      )}

      {section === 'clutch' && (
        <TeamClutchDetail tricode={upper} teamId={teamId} data={clutchData} error={clutchError} season={season} />
      )}

      {section === 'quarters' && <>
      <p className="muted splits-sub">
        Across {team.games} games this season. Rank badge on the NET row shows league position (1 = best in that quarter).
      </p>

      <div className="table-wrap splits-table-wrap">
        <table className="splits-table splits-team-table">
          <thead>
            <tr>
              <th className="splits-stat-col">Stat</th>
              <th className="splits-season-col">Season</th>
              {QUARTERS.map((q) => (
                <th key={q}>{q}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {STAT_ROWS.map((row) => {
              // Season cell data pulled from league_team_stats (NBA.com totals)
              const seasonTeam = leagueTotals?.[String(teamId)]
              const seasonVal = seasonTeam?.[row.seasonId]
              const seasonRankInfo = seasonRanks[row.id]?.map?.[String(teamId)]
              const seasonNeutral = seasonRanks[row.id]?.neutral
              const seasonPillClass = seasonVal == null
                ? ''
                : seasonNeutral
                  ? 'ts-value-mid'
                  : rankClass(seasonRankInfo?.rank, seasonRankInfo?.total)
              return (
              <tr key={row.id}>
                <td className="splits-stat-col">{row.label}</td>
                <td className="splits-season-col">
                  <span className={`splits-pill ${seasonPillClass}`}>{row.fmt(seasonVal)}</span>
                  {seasonRankInfo && <span className="splits-rank-badge">#{seasonRankInfo.rank}</span>}
                </td>
                {QUARTERS.map((q) => {
                  const entry = team.quarters[q] || {}
                  const val = entry[row.id]
                  const rankInfo = ranks[row.id]?.[q]?.map?.[String(teamId)]
                  const neutral = ranks[row.id]?.[q]?.neutral
                  const pillClass = val == null
                    ? ''
                    : neutral
                      ? 'ts-value-mid'
                      : rankClass(rankInfo?.rank, rankInfo?.total)
                  return (
                    <td key={q}>
                      <span className={`splits-pill ${pillClass}`}>{row.fmt(val)}</span>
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

      <p className="muted splits-footer">
        OT combines all overtime periods across the {team.quarters.OT?.games_with_ot ?? 0} games that reached one.
        Pace is possessions per 48 min of game time, computed from real elapsed seconds in each period.
      </p>
      </>}
    </section>
  )
}

// ────────────────────────────────────────────────────────────────────
// Team detail Clutch sub-view: this team's clutch numbers at full detail.
// Mirrors the TeamClutchCard layout but larger — big NET + rank, record,
// OFF/DEF/Pace with rank-colored pills, plus total clutch minutes.
function TeamClutchDetail({ tricode, teamId, data, error, season }) {
  if (error) return <p className="muted">Clutch stats aren't available for the {season} season.</p>
  if (!data) return <p className="muted">Loading clutch stats…</p>
  const t = data.teams?.[String(teamId)]
  if (!t || !t.clutch_games) return <p className="muted">{tricode} hasn't hit the clutch window yet this season.</p>

  const nClutch = Object.values(data.teams).filter((x) => x.clutch_games > 0).length
  const offRank = rankTeams(data.teams, 'off_rtg', false)[String(teamId)]
  const defRank = rankTeams(data.teams, 'def_rtg', true)[String(teamId)]

  const signedNet = (t.net_rtg > 0 ? '+' : '') + t.net_rtg.toFixed(1)
  const netPill = rankClass(t.net_rank, nClutch)

  return (
    <>
      <p className="muted splits-sub">
        NBA-standard clutch: last 5:00 of Q4/OT with the margin within 5 points. {t.clutch_games} games this season ({t.clutch_wins}-{t.clutch_losses}).
      </p>
      <div className="tcd-hero">
        <div>
          <div className="tcd-eyebrow">Clutch NET</div>
          <div className={`tcd-value ${netPill}`}>{signedNet}</div>
          <div className="tcd-sub">#{t.net_rank} of {nClutch}</div>
        </div>
        <div>
          <div className="tcd-eyebrow">Record</div>
          <div className="tcd-value">{t.clutch_wins}-{t.clutch_losses}</div>
          <div className="tcd-sub">in {t.clutch_games} games</div>
        </div>
        <div>
          <div className="tcd-eyebrow">Clutch Min</div>
          <div className="tcd-value">{t.clutch_min?.toFixed?.(1) ?? '—'}</div>
          <div className="tcd-sub">total</div>
        </div>
      </div>

      <div className="table-wrap splits-table-wrap">
        <table className="splits-table splits-team-table">
          <thead>
            <tr>
              <th className="splits-stat-col">Stat</th>
              <th>Value</th>
            </tr>
          </thead>
          <tbody>
            <tr><td className="splits-stat-col">OFF</td>
              <td>
                <span className={`splits-pill ${rankClass(offRank?.rank, offRank?.total)}`}>{t.off_rtg?.toFixed?.(1) ?? '—'}</span>
                {offRank && <span className="splits-rank-badge">#{offRank.rank}</span>}
              </td></tr>
            <tr><td className="splits-stat-col">DEF</td>
              <td>
                <span className={`splits-pill ${rankClass(defRank?.rank, defRank?.total)}`}>{t.def_rtg?.toFixed?.(1) ?? '—'}</span>
                {defRank && <span className="splits-rank-badge">#{defRank.rank}</span>}
              </td></tr>
            <tr><td className="splits-stat-col">Pace</td>
              <td>
                <span className="splits-pill ts-value-mid">{t.pace?.toFixed?.(1) ?? '—'}</span>
              </td></tr>
          </tbody>
        </table>
      </div>
    </>
  )
}

// Rank all teams on a given field. Returns {team_id: {rank, total}}.
// lowerIsBetter inverts (used for DEF).
function rankTeams(teams, field, lowerIsBetter) {
  const entries = Object.entries(teams)
    .filter(([, t]) => t.clutch_games > 0 && t[field] != null)
    .map(([tid, t]) => ({ tid, v: t[field] }))
  entries.sort((a, b) => lowerIsBetter ? a.v - b.v : b.v - a.v)
  const out = {}
  entries.forEach((e, i) => { out[e.tid] = { rank: i + 1, total: entries.length } })
  return out
}

// Rank thresholds scale with the pool size so OT (fewer teams with data)
// still produces sensible buckets. Top third = good, bottom third = bad.
function rankClass(rank, total) {
  if (!rank || !total) return ''
  const pct = rank / total
  if (pct <= 0.33) return 'ts-value-good'
  if (pct >= 0.67) return 'ts-value-bad'
  return 'ts-value-mid'
}

// ────────────────────────────────────────────────────────────────────
// Team detail Event Sequences — two side-by-side tables (Offense |
// Defense) with rows = chain types, cols = Count / Pts/game / PPP /
// FG% / Rank. Shows the full picture of how this team scores and
// allows across all six chain types.
const SEQ_CHAINS_DETAIL = [
  { id: 'paint',              label: 'Paint' },
  { id: 'fast_break',         label: 'Fast Break' },
  { id: 'transition_livetov', label: 'Transition (Live TO)' },
  { id: 'second_chance',      label: 'Second Chance' },
  { id: 'off_turnovers',      label: 'Off Turnovers' },
  { id: 'and_ones',           label: 'And-Ones' },
]

function TeamSequencesDetail({ tricode, teamId, data, error, season }) {
  if (error) return <p className="muted">Event-sequence stats aren\'t available for the {season} season.</p>
  if (!data) return <p className="muted">Loading event-sequence stats…</p>
  const t = data.teams?.[String(teamId)]
  if (!t) return <p className="muted">No event-sequence data for {tricode} yet.</p>

  const renderTable = (side) => (
    <div className="seq-detail-wrap">
      <h3 className={`seq-detail-heading seq-side-${side}`}>
        {side === 'offense' ? 'Offense' : 'Defense'}
      </h3>
      <p className="muted seq-detail-sub">
        {side === 'offense'
          ? 'Points you score in each situation.'
          : "Points opponents score against you in each situation."}
      </p>
      <div className="table-wrap">
        <table className="splits-table seq-detail-table">
          <thead>
            <tr>
              <th className="splits-stat-col seq-chain-col">Chain</th>
              <th>Pts/g</th>
              <th>PPP</th>
              <th>FG%</th>
              <th>Rank</th>
            </tr>
          </thead>
          <tbody>
            {SEQ_CHAINS_DETAIL.map((c) => {
              const e = t[side][c.id]
              if (!e) return null
              const rank = e.pts_rank
              const pillClass = rankClass(rank, 30)
              return (
                <tr key={c.id}>
                  <td className="splits-stat-col seq-chain-col">{c.label}</td>
                  <td>{e.per_game_pts != null ? e.per_game_pts.toFixed(1) : '—'}</td>
                  <td>{e.ppp != null ? e.ppp.toFixed(2) : '—'}</td>
                  <td>{e.fg_pct != null ? (e.fg_pct * 100).toFixed(1) + '%' : '—'}</td>
                  <td>
                    <span className={`splits-pill ${pillClass}`}>{rank ? `#${rank}` : '—'}</span>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )

  return (
    <>
      <p className="muted splits-sub">
        {tricode}&apos;s scoring and allowed-scoring across six event-driven chain types.
      </p>
      <div className="seq-detail-row">
        {renderTable('offense')}
        {renderTable('defense')}
      </div>
    </>
  )
}
