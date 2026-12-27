/**
 * LeagueLeadersStrip — wide, short strip of mini-leaderboards for
 * the league home page. Five columns side by side, each showing the
 * Top 5 in one stat: PPG / APG / RPG / TS% / Stocks (STL+BLK).
 *
 * Dec 27, 2026. Added to fill the space beside Standings on the
 * desktop home page now that Tonight's Games moved up to full-width.
 * Reads from league_leaderboards — no new fetch. Click any row to
 * open that player's profile.
 *
 * Minimum 10 GP per stat to filter out small-sample noise.
 */
import { Link } from 'react-router-dom'
import PlayerHeadshot from './PlayerHeadshot'

const MIN_GP = 10
const TOP_N = 5

// Each column: { key, label, pick(playerObj) => numeric stat (nullable), fmt(value) }
const CATEGORIES = [
  {
    key: 'ppg',
    label: 'Points',
    pick: (p) => p.overall?.ppg ?? p.ppg ?? null,
    fmt: (v) => v.toFixed(1),
  },
  {
    key: 'apg',
    label: 'Assists',
    pick: (p) => p.overall?.apg ?? p.apg ?? null,
    fmt: (v) => v.toFixed(1),
  },
  {
    key: 'rpg',
    label: 'Rebounds',
    pick: (p) => p.defense?.rpg ?? null,
    fmt: (v) => v.toFixed(1),
  },
  {
    key: 'ts_pct',
    label: 'TS%',
    // Require a floor of scoring volume so non-shooters don't top this list
    pick: (p) => {
      const fga_total = p.overall?.fga_total ?? 0
      if (fga_total < 150) return null
      return p.overall?.ts_pct ?? p.ts_pct ?? null
    },
    fmt: (v) => `${(v * 100).toFixed(1)}%`,
  },
  {
    key: 'stocks',
    label: 'Stocks',  // steals + blocks
    pick: (p) => {
      const s = p.defense?.spg
      const b = p.defense?.bpg
      if (s == null || b == null) return null
      return s + b
    },
    fmt: (v) => v.toFixed(1),
  },
]

function topN(players, pick) {
  return players
    .filter((p) => (p.gp ?? 0) >= MIN_GP)
    .map((p) => ({ p, v: pick(p) }))
    .filter(({ v }) => v != null && !Number.isNaN(v))
    .sort((a, b) => b.v - a.v)
    .slice(0, TOP_N)
}

export default function LeagueLeadersStrip({ leaderboards }) {
  if (!leaderboards?.players?.length) return null
  const players = leaderboards.players

  return (
    <section className="league-leaders-strip">
      <div className="lls-header">
        <h3 className="lls-title">League Leaders</h3>
        <Link to="/leaders" className="lls-see-all">See full page →</Link>
      </div>
      <div className="lls-grid">
        {CATEGORIES.map((cat) => {
          const top = topN(players, cat.pick)
          return (
            <div key={cat.key} className="lls-col">
              <div className="lls-col-label">{cat.label}</div>
              <ol className="lls-list">
                {top.map(({ p, v }, i) => (
                  <li key={p.id} className="lls-row">
                    <span className="lls-rank">{i + 1}</span>
                    <PlayerHeadshot playerId={p.id} name={p.name} size={28} />
                    <Link to={`/players/${p.id}`} className="lls-name-link">
                      <span className="lls-name">{p.name}</span>
                      <span className="lls-team">{p.team}</span>
                    </Link>
                    <span className="lls-value">{cat.fmt(v)}</span>
                  </li>
                ))}
              </ol>
            </div>
          )
        })}
      </div>
    </section>
  )
}
