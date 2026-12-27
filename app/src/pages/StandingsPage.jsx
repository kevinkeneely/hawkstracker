import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import ScheduleStrip from '../components/ScheduleStrip'
import { useActiveTeam } from '../contexts/TeamContext'
import TeamLogo from '../components/TeamLogo'

// Phase 2 of the league-wide pivot (Dec 3, 2026): row highlighting now
// follows the active team from TeamContext rather than being hardcoded
// to Hawks. CSS class renamed hawks-row -> active-team-row to match the
// new semantics (Hawks was a special case of the active-team pattern).
//
// Dec 25, 2026: added a NET column at the far right — originally
// clutch net rating from team_clutch, switched Dec 27 to full-season
// NET rating from league_team_stats-<SEASON>.json (per Kevin — the
// clutch value was interesting but regular NET is the cleaner
// at-a-glance team-strength summary alongside the W-L). Rank
// computed client-side by sorting the 30 teams by net_rating desc.
// Value is pill-colored by rank (green=top-10, mid=11-20, red=21+)
// via the shared .ts-value-* classes. Column is hidden on narrow
// viewports (≤640px) because the standings table is already dense
// on mobile.

export default function StandingsPage({ standingsData, season }) {
  const { activeTeamId } = useActiveTeam()
  const [netMap, setNetMap] = useState(null)

  useEffect(() => {
    if (!season) return
    let cancelled = false
    setNetMap(null)
    fetch(`/league_team_stats-${season}.json`)
      .then(async (r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        return r.json()
      })
      .then((d) => {
        if (cancelled) return
        const teams = d?.teams || []
        // Rank by net_rating desc; stable sort so ties keep input order.
        const sorted = [...teams].sort((a, b) => (b.net_rating ?? -Infinity) - (a.net_rating ?? -Infinity))
        const map = {}
        sorted.forEach((t, i) => {
          map[String(t.id)] = { net_rating: t.net_rating, net_rank: i + 1 }
        })
        setNetMap(map)
      })
      .catch(() => { if (!cancelled) setNetMap({}) })  // graceful fallback — column renders '—'
    return () => { cancelled = true }
  }, [season])

  if (!standingsData) return null

  return (
    <div className="standings">
      <ScheduleStrip season={season} />
      <ConferenceTable name="Eastern Conference" teams={standingsData.east} activeTeamId={activeTeamId} netMap={netMap} />
      <ConferenceTable name="Western Conference" teams={standingsData.west} activeTeamId={activeTeamId} netMap={netMap} />
    </div>
  )
}

function ConferenceTable({ name, teams, activeTeamId, netMap }) {
  return (
    <div className="conference">
      <h2 className="conference-name">{name}</h2>
      <table className="standings-table">
        <thead>
          <tr>
            <th>#</th>
            <th>Team</th>
            <th>W-L</th>
            <th>PCT</th>
            <th>GB</th>
            <th>L10</th>
            <th>Streak</th>
            <th className="standings-clutch-col">NET</th>
          </tr>
        </thead>
        <tbody>
          {teams.map((t) => (
            <tr
              key={t.team_id}
              className={t.team_id === activeTeamId ? 'active-team-row' : ''}
            >
              <td>{t.conf_rank}</td>
              <td>
                <Link
                  to={`/${t.abbr}`}
                  className={t.team_id === activeTeamId ? 'active-team-row-link team-row-link' : 'team-row-link'}
                >
                  <TeamLogo teamId={t.team_id} size={20} className="team-row-logo" />
                  <span className="team-name-full">{t.name}</span>
                  <span className="team-name-abbr">{t.abbr}</span>
                </Link>
              </td>
              <td>{t.w}-{t.l}</td>
              <td>{formatPct(t.pct)}</td>
              <td>{formatGb(t.gb)}</td>
              <td>{t.last_10}</td>
              <td>{t.streak}</td>
              <td className="standings-clutch-col">{renderNet(netMap, t.team_id)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// Clutch cell: pill-colored NET rating, "—" when data missing or team has
// Mirrors rankTextClass() from TeamClutchCard / TeamStats.
function renderNet(netMap, teamId) {
  if (!netMap) return ''  // still loading — blank rather than '—' to avoid flash
  const t = netMap[String(teamId)]
  if (!t || t.net_rating == null) return '—'
  const signed = (t.net_rating > 0 ? '+' : '') + t.net_rating.toFixed(1)
  return <span className={`standings-clutch-pill ${rankTextClass(t.net_rank)}`}>{signed}</span>
}

function rankTextClass(rank) {
  if (rank == null) return ''
  if (rank <= 10) return 'ts-value-good'
  if (rank >= 21) return 'ts-value-bad'
  return 'ts-value-mid'
}

// ".500" style — no leading zero.
function formatPct(pct) {
  if (pct == null) return '—'
  return pct.toFixed(3).replace(/^0/, '')
}

// Show "—" for 0 games back; otherwise show the number.
function formatGb(gb) {
  if (gb == null || gb === 0) return '—'
  return gb.toString()
}
