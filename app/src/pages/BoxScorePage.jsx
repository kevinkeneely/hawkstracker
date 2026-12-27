import { createContext, useContext, useEffect, useMemo, useState } from 'react'
import PlayerHeadshot from '../components/PlayerHeadshot'
import { Link, useParams } from 'react-router-dom'
import {
  HUSTLE_GLOSSARY,
  DEFENSE_GLOSSARY,
  SHOOTING_GLOSSARY,
  PLAYMAKING_GLOSSARY,
} from '../data/boxScoreGlossary'
import UpcomingGamePrediction from '../components/UpcomingGamePrediction'
import UpcomingGamePlayerProjections from '../components/UpcomingGamePlayerProjections'
import MatchupPreview from '../components/MatchupPreview'
import CalibrationDiagram from '../components/CalibrationDiagram'
import GameRecap from '../components/GameRecap'
import { SHOW_PROJECTIONS } from '../config/features'
import { HAWKS_TEAM_ID, TRICODE_TO_TEAM_ID, tricodeFor } from '../lib/teamIds'

/**
 * findLeagueGame — look up a game by id across the whole league schedule.
 * Returns a canonical shape with explicit home/away tricodes and team_ids,
 * or null if the game isn't scheduled (or the schedule isn't loaded yet).
 *
 * The league_schedule file stores each game twice (once under the home
 * team, once under the away team), each entry with `home_away` describing
 * that team's perspective. We take the first matching entry we find and
 * derive the canonical home/away from it.
 */
function findLeagueGame(scheduleData, gameId) {
  if (!scheduleData?.schedules_by_team || !gameId) return null
  for (const [teamIdStr, teamsched] of Object.entries(scheduleData.schedules_by_team)) {
    const teamId = Number(teamIdStr)
    const ownTricode = tricodeFor(teamId)
    if (!ownTricode) continue  // non-team keys in the file (e.g. 50015)
    const games = teamsched?.games || []
    const g = games.find((game) => game.game_id === gameId)
    if (!g) continue
    const isHome = g.home_away === 'home'
    const homeTricode = isHome ? ownTricode : g.opp_tricode
    const awayTricode = isHome ? g.opp_tricode : ownTricode
    return {
      game_id: g.game_id,
      date: g.date,
      status: g.status,
      status_code: g.status_code,
      home_tricode: homeTricode,
      away_tricode: awayTricode,
      home_team_id: TRICODE_TO_TEAM_ID[homeTricode],
      away_team_id: TRICODE_TO_TEAM_ID[awayTricode],
    }
  }
  return null
}

import TeamLogo from '../components/TeamLogo'
import BackLink from '../components/BackLink'
import { BLOB_BOXSCORE_BASE } from '../lib/blob'
import { useActiveTeam } from '../contexts/TeamContext'

// Context: Set<number> of Hawks player ids. Any PlayerRow inside this
// provider can read it with useContext(HawksIdsContext) to decide whether
// to render the name as a Link to /players/:id. This spares us from
// plumbing the Set through four TeamBox wrappers for the advanced tabs.
const HawksIdsContext = createContext(new Set())

// Small helper used by every PlayerRow variant: renders the player's name
// as a <Link> whenever the row carries a player id, otherwise plain text.
// Phase 6 of #35 (Dec 1): the Hawks-only gate was removed — every player's
// name now links to their profile page. Non-Hawks profiles are the pared-
// down Game-Logs-only route added in Phase 5 (NonHawksProfile component).
// HawksIdsContext is still populated upstream in case other consumers want
// it, but PlayerNameCell no longer reads it.
function PlayerNameCell({ id, name, pos, suffix }) {
  const nameNode = (
    <>
      {name}
      {pos && <span className="boxscore-pos"> {pos}</span>}
      {suffix}
    </>
  )
  // Dec 8: headshot to the left of the player name on every box score row.
  // Shared .player-name-cell flex layout keeps the headshot + link aligned.
  return (
    <td className="col-player">
      <div className="player-name-cell">
        <PlayerHeadshot playerId={id} name={typeof name === 'string' ? name : undefined} size={26} />
        {id != null
          ? <Link to={`/players/${id}`} className="boxscore-player-link">{nameNode}</Link>
          : nameNode}
      </div>
    </td>
  )
}

/** Collapsible glossary rendered at the bottom of each advanced-stats tab.
 *  entries: array of { label, def, formula? }. Uses a native <details>
 *  element so it's accessible and works on mobile without JS wiring. */
function BoxScoreGlossary({ entries }) {
  return (
    <details className="boxscore-glossary">
      <summary className="boxscore-glossary-summary">
        Glossary — what do these stats mean?
      </summary>
      <dl className="boxscore-glossary-list">
        {entries.map((e) => (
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
  )
}

function formatGameDate(iso) {
  if (!iso) return ''
  const d = new Date(iso + 'T12:00:00')
  return d.toLocaleDateString('en-US', {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
    year: 'numeric',
  })
}

function fmtInt(v) {
  return v == null ? '—' : String(v)
}

function fmtMinutes(min) {
  if (min == null || min === '') return '—'
  // NBA returns MIN as either "MM:SS" string or a plain number
  if (typeof min === 'string' && min.includes(':')) return min
  return `${Math.round(Number(min))}`
}

function fmtMA(made, attempted) {
  if (made == null || attempted == null) return '—'
  return `${made}-${attempted}`
}

function fmtPlusMinus(v) {
  if (v == null) return '—'
  const n = Number(v)
  return n > 0 ? `+${n}` : `${n}`
}

// Nov 23: color the +/- cell by sign. Green for positive, red for negative,
// neutral for zero/null — matching the rank-good / rank-bad convention
// used elsewhere (stat tiles, Hustle/Clutch percentile fills), so the
// box score looks like it belongs with the rest of the site.
function parseMinutes(min) {
  // NBA returns MIN as either "MM:SS" string or a plain number (in minutes).
  // Return minutes as a float for summation. Null/empty → 0.
  if (min == null || min === '') return 0
  if (typeof min === 'string' && min.includes(':')) {
    const [mm, ss] = min.split(':').map((n) => parseInt(n, 10))
    return (isNaN(mm) ? 0 : mm) + (isNaN(ss) ? 0 : ss / 60)
  }
  const n = Number(min)
  return isNaN(n) ? 0 : n
}

function plusMinusClass(v) {
  if (v == null) return ''
  const n = Number(v)
  if (n > 0) return 'bx-pm-good'
  if (n < 0) return 'bx-pm-bad'
  return ''  // n === 0 → neutral
}

export default function BoxScorePage({ season, playerData }) {
  const { id } = useParams()
  const { activeTricode, activeTeamId } = useActiveTeam()

  // Build the Hawks id Set once per playerData change — shared with every
  // PlayerRow below via <HawksIdsContext.Provider>.
  const hawksIds = useMemo(
    () => new Set((playerData?.players || []).map((p) => Number(p.id))),
    [playerData]
  )
  const [box, setBox] = useState(null)
  const [schedule, setSchedule] = useState(null)
  const [loaded, setLoaded] = useState(false)

  // Phase 4 — category tabs. Only Traditional + Hustle have data wired up
  // right now; Defense / Shooting / Playmaking are placeholder stubs for the
  // next session.
  const [category, setCategory] = useState('traditional')
  // Each category lazy-loads its own JSON (or two in Shooting's case) when
  // first selected. Loaded data persists across tab switches so the fetch
  // only runs once per category per visit.
  const [hustle, setHustle] = useState(null)
  const [hustleError, setHustleError] = useState(null)
  const [defense, setDefense] = useState(null)
  const [defenseError, setDefenseError] = useState(null)
  const [playerTrack, setPlayerTrack] = useState(null)
  const [playerTrackError, setPlayerTrackError] = useState(null)
  const [scoring, setScoring] = useState(null)
  const [scoringError, setScoringError] = useState(null)

  useEffect(() => {
    if (category === 'hustle' && !hustle && !hustleError) {
      fetch(`${BLOB_BOXSCORE_BASE}/${id}-hustle.json`)
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error('not available'))))
        .then((d) => setHustle(d?.boxScoreHustle || null))
        .catch((e) => setHustleError(e.message))
    }
    if (category === 'defense' && !defense && !defenseError) {
      fetch(`${BLOB_BOXSCORE_BASE}/${id}-defensive.json`)
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error('not available'))))
        .then((d) => setDefense(d?.boxScoreDefensive || null))
        .catch((e) => setDefenseError(e.message))
    }
    // Playmaking and Shooting both need the player-track file. Shooting also
    // needs the scoring file. Fire whichever requests are missing.
    const needsPlayerTrack = category === 'playmaking' || category === 'shooting'
    if (needsPlayerTrack && !playerTrack && !playerTrackError) {
      fetch(`${BLOB_BOXSCORE_BASE}/${id}-player-track.json`)
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error('not available'))))
        .then((d) => setPlayerTrack(d?.boxScorePlayerTrack || null))
        .catch((e) => setPlayerTrackError(e.message))
    }
    if (category === 'shooting' && !scoring && !scoringError) {
      fetch(`${BLOB_BOXSCORE_BASE}/${id}-scoring.json`)
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error('not available'))))
        .then((d) => setScoring(d?.boxScoreScoring || null))
        .catch((e) => setScoringError(e.message))
    }
  }, [category, id, hustle, hustleError, defense, defenseError, playerTrack, playerTrackError, scoring, scoringError])

  useEffect(() => {
    setLoaded(false)
    // Always fetch the league schedule — any game clicked from Tonight's Games
    // or an opponent page may not be on the active team's schedule. Dropped
    // the ATL fast-path (perf delta negligible, simpler to reason about).
    Promise.all([
      fetch(`${BLOB_BOXSCORE_BASE}/${id}.json`)
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
      season
        ? fetch(`/league_schedule-${season}.json`)
            .then((r) => (r.ok ? r.json() : null))
            .catch(() => null)
        : Promise.resolve(null),
    ]).then(([b, s]) => {
      setBox(b)
      setSchedule(s)
      setLoaded(true)
    })
  }, [id, season])

  if (!loaded) return <p>Loading…</p>

  // Find the game across the whole league schedule, not just one team's
  // slice — the user may have clicked a game card for a matchup that
  // doesn't involve the active team (e.g. from Tonight's Games on the
  // league home). Returns a canonical shape with explicit home/away
  // tricodes + team_ids, so downstream can pick the display perspective
  // without re-interrogating `home_away`.
  const game = findLeagueGame(schedule, id)

  // Which team drives the preview header + projections. If the active
  // team is one of the two participants, use the active team (keeps the
  // existing team-page experience unchanged). Otherwise default to the
  // home team — standard sports convention is "AWAY @ HOME".
  const displayTeamId = game
    ? (activeTeamId === game.home_team_id || activeTeamId === game.away_team_id
        ? activeTeamId
        : game.home_team_id)
    : null
  const displayIsHome = game && displayTeamId === game.home_team_id
  const displayTricode = displayIsHome ? game?.home_tricode : game?.away_tricode
  const oppTricode = displayIsHome ? game?.away_tricode : game?.home_tricode
  const oppTeamId = TRICODE_TO_TEAM_ID[oppTricode]
  if (!box && game && game.status_code !== 3) {
    const vsAt = displayIsHome ? 'vs' : '@'
    return (
      <div className="boxscore">
<BackLink className="boxscore-back" />
        <header className="boxscore-header">
          <div className="boxscore-date">{formatGameDate(game.date)}</div>
          <h1>
            <Link to={`/${displayTricode}`} className="boxscore-team-name" title={`Open ${displayTricode} team page`}><TeamLogo tricode={displayTricode} size={28} />{displayTricode}</Link>{' '}
            <span className="boxscore-vs">{vsAt}</span>{' '}
            <Link to={`/${oppTricode}`} className="boxscore-team-name" title={`Open ${oppTricode} team page`}><TeamLogo tricode={oppTricode} size={28} />{oppTricode}</Link>
          </h1>
          <p className="boxscore-upcoming-note">Scheduled: {game.status || 'TBD'}</p>
          <p className="boxscore-upcoming-sub">
            Box score will appear here after the game is played.
          </p>
        </header>
        {/* Matchup preview — the same head-to-head card the Team Stats tab
            renders for an active team's next game, but driven by this
            specific game's two teams. Stats pulled from league_team_stats
            so they refresh every daily pipeline run. Shown whether or not
            SHOW_PROJECTIONS is on — this card doesn't contain any model
            output, just current-season team stats + each team's last 5. */}
        {game.home_team_id && game.away_team_id && (
          <MatchupPreview
            awayTeamId={game.away_team_id}
            homeTeamId={game.home_team_id}
          />
        )}
        {/* Pre-game projections hidden behind SHOW_PROJECTIONS flag
            (Dec 22, 2026 — model being perfected in private before a
            paywall rollout). Pipeline keeps generating predictions +
            backtest + calibration data; only the frontend surfaces are
            gated. Flip the flag in config/features.js to re-enable. */}
        {SHOW_PROJECTIONS && (
          <>
            <UpcomingGamePrediction
              teamId={displayTeamId}
              oppTricode={oppTricode}
              teamIsHome={displayIsHome}
              gameDate={game.date}
            />
            <UpcomingGamePlayerProjections
              teamId={displayTeamId}
              oppTricode={oppTricode}
              gameDate={game.date}
              teamIsHome={displayIsHome}
            />
            {oppTeamId && (
              <UpcomingGamePlayerProjections
                teamId={oppTeamId}
                oppTricode={displayTricode}
                gameDate={game.date}
                teamIsHome={!displayIsHome}
              />
            )}
            {/* #21 full reliability diagram — collapsed by default.
                Callout under the game projection tiles (UpcomingGamePrediction)
                carries the game-specific honesty line; this is the season-wide
                context for curious users. */}
            <details className="boxscore-calibration-details">
              <summary>How well-calibrated are our forecasts this season?</summary>
              <CalibrationDiagram season={season} compact />
            </details>
          </>
        )}
      </div>
    )
  }

  if (!box) {
    return (
      <div className="boxscore-missing">
        <BackLink />
        <p>Box score unavailable.</p>
      </div>
    )
  }

  const playerRs = box.resultSets.find((rs) => rs.name === 'PlayerStats')
  const idx = {}
  playerRs.headers.forEach((h, i) => (idx[h] = i))
  const rows = playerRs.rowSet.map((r) => ({
    team: r[idx.TEAM_ABBREVIATION],
    id: r[idx.PLAYER_ID],
    name: r[idx.PLAYER_NAME],
    pos: r[idx.START_POSITION],
    min: r[idx.MIN],
    pts: r[idx.PTS],
    reb: r[idx.REB],
    ast: r[idx.AST],
    stl: r[idx.STL],
    blk: r[idx.BLK],
    tov: r[idx.TO],
    fgm: r[idx.FGM],
    fga: r[idx.FGA],
    fg3m: r[idx.FG3M],
    fg3a: r[idx.FG3A],
    ftm: r[idx.FTM],
    fta: r[idx.FTA],
    plusMinus: r[idx.PLUS_MINUS],
  }))

  // Group by team, Hawks first
  const byTeam = {}
  for (const r of rows) {
    if (!byTeam[r.team]) byTeam[r.team] = []
    byTeam[r.team].push(r)
  }
  const teams = Object.keys(byTeam).sort((a, b) =>
    a === 'ATL' ? -1 : b === 'ATL' ? 1 : 0
  )

  // Team totals
  const teamRs = box.resultSets.find((rs) => rs.name === 'TeamStats')
  const teamIdx = {}
  teamRs.headers.forEach((h, i) => (teamIdx[h] = i))
  const teamScores = {}
  for (const r of teamRs.rowSet) {
    teamScores[r[teamIdx.TEAM_ABBREVIATION]] = r[teamIdx.PTS]
  }

  // Which team won — for the loser-fade treatment on the header. Returns
  // null on a tie (shouldn't happen in NBA regulation/OT, but safety).
  const maxScore = Math.max(...Object.values(teamScores))
  const tiedAtMax = Object.values(teamScores).filter((s) => s === maxScore).length > 1
  const winnerTricode = tiedAtMax
    ? null
    : Object.keys(teamScores).find((t) => teamScores[t] === maxScore)

  return (
    <HawksIdsContext.Provider value={hawksIds}>
    <div className="boxscore">
<BackLink className="boxscore-back" />

      <header className="boxscore-header">
        {game && <div className="boxscore-date">{formatGameDate(game.date)}</div>}
        <h1>
          {teams.map((t, i) => {
            const isLoser = winnerTricode != null && t !== winnerTricode
            const faded = isLoser ? ' boxscore-team--loser' : ''
            return (
              <span key={t}>
                {i > 0 && <span className="boxscore-vs"> vs </span>}
                <Link
                  to={`/${t}`}
                  className={`boxscore-team-name${faded}`}
                  title={`Open ${t} team page`}
                >
                  <TeamLogo tricode={t} size={28} />
                  {t}
                </Link>{' '}
                <span className={`boxscore-team-score${faded}`}>{teamScores[t] ?? '—'}</span>
              </span>
            )
          })}
        </h1>
      </header>

      <GameRecap gameId={id} teams={teams} teamScores={teamScores} />

      <CategoryTabs active={category} onChange={setCategory} />

      {category === 'traditional' && teams.map((team) => (
        <TeamBox key={team} team={team} players={byTeam[team]} />
      ))}

      {category === 'hustle' && (
        <HustleView
          hustle={hustle}
          error={hustleError}
          teamsOrder={teams}
        />
      )}

      {category === 'defense' && (
        <DefenseView
          defense={defense}
          error={defenseError}
          teamsOrder={teams}
        />
      )}

      {category === 'shooting' && (
        <ShootingView
          playerTrack={playerTrack}
          scoring={scoring}
          error={playerTrackError || scoringError}
          teamsOrder={teams}
        />
      )}

      {category === 'playmaking' && (
        <PlaymakingView
          playerTrack={playerTrack}
          error={playerTrackError}
          teamsOrder={teams}
        />
      )}
    </div>
    </HawksIdsContext.Provider>
  )
}

function TeamBox({ team, players }) {
  const { activeTricode } = useActiveTeam()
  const starters = players
    .filter((p) => p.pos)
    .sort((a, b) => (b.min ?? 0) - (a.min ?? 0))
  const bench = players
    .filter((p) => !p.pos && p.min)
    .sort((a, b) => (b.min ?? 0) - (a.min ?? 0))
  const dnp = players.filter((p) => !p.pos && !p.min)

  const teamClass = team === activeTricode ? 'is-active-team' : 'is-opponent'
  return (
    <section className={`boxscore-team ${teamClass}`}>
      <h2><TeamLogo tricode={team} size={22} /><Link to={`/${team}`} className="boxscore-team-section-link" title={`Open ${team} team page`}>{team}</Link></h2>
      <div className="boxscore-table-wrap">
        <table className="boxscore-table">
          <thead>
            <tr>
              <th className="col-player">Player</th>
              <th>MIN</th>
              <th>PTS</th>
              <th>REB</th>
              <th>AST</th>
              <th>STL</th>
              <th>BLK</th>
              <th>TO</th>
              <th>FG</th>
              <th>3PT</th>
              <th>FT</th>
              <th>+/−</th>
            </tr>
          </thead>
          <tbody>
            {starters.map((p) => <PlayerRow key={p.name} p={p} />)}
            {bench.length > 0 && (
              <tr className="boxscore-divider">
                <td colSpan={12}>Bench</td>
              </tr>
            )}
            {bench.map((p) => <PlayerRow key={p.name} p={p} />)}
          </tbody>
          <tfoot>
            <TotalsRow players={players} />
          </tfoot>
        </table>
      </div>
      {dnp.length > 0 && (
        <p className="boxscore-dnp">
          DNP: {dnp.map((p) => p.name).join(', ')}
        </p>
      )}
    </section>
  )
}

function PlayerRow({ p }) {
  return (
    <tr>
      <PlayerNameCell id={p.id} name={p.name} pos={p.pos} />
      <td>{fmtMinutes(p.min)}</td>
      <td>{fmtInt(p.pts)}</td>
      <td>{fmtInt(p.reb)}</td>
      <td>{fmtInt(p.ast)}</td>
      <td>{fmtInt(p.stl)}</td>
      <td>{fmtInt(p.blk)}</td>
      <td>{fmtInt(p.tov)}</td>
      <td>{fmtMA(p.fgm, p.fga)}</td>
      <td>{fmtMA(p.fg3m, p.fg3a)}</td>
      <td>{fmtMA(p.ftm, p.fta)}</td>
      <td className={plusMinusClass(p.plusMinus)}>{fmtPlusMinus(p.plusMinus)}</td>
    </tr>
  )
}

/**
 * Team totals footer row for TeamBox. Sums the per-player stats and
 * renders a bold tfoot row below the player list. +/- is intentionally
 * blank — summing each player's +/- across the roster double-counts
 * (many players share the floor on each stint). MIN totals to ~240 for
 * a regulation game (+25 per OT), from "MM:SS" strings per player.
 */
function TotalsRow({ players }) {
  // Only players who actually played (ignore DNPs / null mins).
  const active = players.filter((p) => p.min != null && p.min !== '')
  const sum = (key) =>
    active.reduce((acc, p) => acc + (p[key] == null ? 0 : Number(p[key])), 0)
  const totalMinutes = active.reduce((acc, p) => acc + parseMinutes(p.min), 0)
  return (
    <tr className="boxscore-totals">
      <td className="col-player">Totals</td>
      <td>{Math.round(totalMinutes)}</td>
      <td>{sum('pts')}</td>
      <td>{sum('reb')}</td>
      <td>{sum('ast')}</td>
      <td>{sum('stl')}</td>
      <td>{sum('blk')}</td>
      <td>{sum('tov')}</td>
      <td>{fmtMA(sum('fgm'), sum('fga'))}</td>
      <td>{fmtMA(sum('fg3m'), sum('fg3a'))}</td>
      <td>{fmtMA(sum('ftm'), sum('fta'))}</td>
      <td />
    </tr>
  )
}


const CATEGORY_LABEL = {
  traditional: 'Traditional',
  hustle: 'Hustle',
  defense: 'Defense',
  shooting: 'Shooting',
  playmaking: 'Playmaking',
}

const CATEGORY_ORDER = ['traditional', 'hustle', 'defense', 'shooting', 'playmaking']

function CategoryTabs({ active, onChange }) {
  return (
    <div className="boxscore-category-tabs">
      {CATEGORY_ORDER.map((key) => (
        <button
          key={key}
          type="button"
          className={`boxscore-category-tab ${active === key ? 'active' : ''}`}
          onClick={() => onChange(key)}
        >
          {CATEGORY_LABEL[key]}
        </button>
      ))}
    </div>
  )
}

function HustleView({ hustle, error, teamsOrder }) {
  if (error) {
    return (
      <div className="boxscore-category-placeholder">
        <p>Hustle stats not published by NBA.com yet.</p>
        <p className="boxscore-category-placeholder-sub">
          These usually appear a few hours after the game ends — check back later today.
        </p>
      </div>
    )
  }
  if (!hustle) {
    return <p className="boxscore-category-loading">Loading hustle stats…</p>
  }
  // Also treat "file exists but nothing in it" as not-yet-published. NBA.com
  // sometimes publishes a stub (1 DNP sentinel per team) immediately after a
  // game, then backfills the real rows a few hours later. If neither team
  // has any rotation players with minutes, show the same placeholder as the
  // hard-fail error path above.
  const hasRotation = (team) =>
    (team?.players || []).some((p) => {
      const mins = p?.statistics?.minutes
      return mins && mins !== '0:00' && mins !== '00:00'
    })
  if (!hasRotation(hustle.homeTeam) && !hasRotation(hustle.awayTeam)) {
    return (
      <div className="boxscore-category-placeholder">
        <p>Hustle stats not published by NBA.com yet.</p>
        <p className="boxscore-category-placeholder-sub">
          These usually appear a few hours after the game ends — check back later today.
        </p>
      </div>
    )
  }
  // NBA.com v2 shape — group into home/away, then order teams Hawks-first.
  const teams = [
    { ...hustle.homeTeam, _side: 'home' },
    { ...hustle.awayTeam, _side: 'away' },
  ].filter((t) => t && t.teamTricode)
  // Match the Traditional view's team ordering (Hawks first). teamsOrder has
  // tricodes in display order.
  const ordered = [...teams].sort((a, b) => {
    const ai = teamsOrder.indexOf(a.teamTricode)
    const bi = teamsOrder.indexOf(b.teamTricode)
    return (ai === -1 ? 999 : ai) - (bi === -1 ? 999 : bi)
  })
  return (
    <>
      {ordered.map((team) => (
        <HustleTeamBox key={team.teamTricode} team={team} />
      ))}
      <BoxScoreGlossary entries={HUSTLE_GLOSSARY} />
    </>
  )
}

function HustleTeamBox({ team }) {
  const { activeTricode } = useActiveTeam()
  const players = (team.players || []).filter((p) => {
    // Skip DNPs — their statistics block is empty/zero. Keep anyone with any
    // minutes.
    const mins = p.statistics?.minutes
    return mins && mins !== '0:00' && mins !== '00:00'
  })
  const teamClass = team.teamTricode === activeTricode ? 'is-active-team' : 'is-opponent'
  return (
    <section className={`boxscore-team ${teamClass}`}>
      <h2><TeamLogo tricode={team.teamTricode} size={22} /><Link to={`/${team.teamTricode}`} className="boxscore-team-section-link" title={`Open ${team.teamTricode} team page`}>{team.teamTricode}</Link></h2>
      <div className="boxscore-table-wrap">
        <table className="boxscore-table">
          <thead>
            <tr>
              <th className="col-player">Player</th>
              <th>MIN</th>
              <th>Contested</th>
              <th>2PT</th>
              <th>3PT</th>
              <th>Defl</th>
              <th>Charges</th>
              <th>SA</th>
              <th>SA PTS</th>
              <th>Loose</th>
              <th>Box Outs</th>
            </tr>
          </thead>
          <tbody>
            {players.map((p) => <HustlePlayerRow key={p.personId} p={p} />)}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function HustlePlayerRow({ p }) {
  const s = p.statistics || {}
  return (
    <tr>
      <PlayerNameCell id={p.personId} name={p.nameI || p.familyName} />
      <td>{fmtMinutes(s.minutes)}</td>
      <td>{fmtInt(s.contestedShots)}</td>
      <td>{fmtInt(s.contestedShots2pt)}</td>
      <td>{fmtInt(s.contestedShots3pt)}</td>
      <td>{fmtInt(s.deflections)}</td>
      <td>{fmtInt(s.chargesDrawn)}</td>
      <td>{fmtInt(s.screenAssists)}</td>
      <td>{fmtInt(s.screenAssistPoints)}</td>
      <td>{fmtInt(s.looseBallsRecoveredTotal)}</td>
      <td>{fmtInt(s.boxOuts)}</td>
    </tr>
  )
}


// ─── Shared helper: order the two teams Hawks-first based on the Traditional
// view's team ordering so the per-category tabs match the top layout. ───
function orderTeams(home, away, teamsOrder) {
  const teams = [home, away].filter((t) => t && t.teamTricode)
  return [...teams].sort((a, b) => {
    const ai = teamsOrder.indexOf(a.teamTricode)
    const bi = teamsOrder.indexOf(b.teamTricode)
    return (ai === -1 ? 999 : ai) - (bi === -1 ? 999 : bi)
  })
}

function fmtPct1(v) {
  if (v == null || !Number.isFinite(Number(v))) return '—'
  return `${(Number(v) * 100).toFixed(1)}%`
}

function fmtFloat1(v) {
  if (v == null || !Number.isFinite(Number(v))) return '—'
  return Number(v).toFixed(1)
}

// Shared predicate: skip DNPs (statistics.minutes empty / zero).
function playedMinutes(p) {
  const m = p.statistics?.minutes
  return m && m !== '0:00' && m !== '00:00'
}

// ─── Defense tab (BoxScoreDefensiveV2) ────────────────────────
function DefenseView({ defense, error, teamsOrder }) {
  if (error) return (
    <div className="boxscore-category-placeholder">
      <p>Defense stats not published by NBA.com yet.</p>
      <p className="boxscore-category-placeholder-sub">
        These usually appear a few hours after the game ends — check back later today.
      </p>
    </div>
  )
  if (!defense) return <p className="boxscore-category-loading">Loading defense stats…</p>
  const ordered = orderTeams(defense.homeTeam, defense.awayTeam, teamsOrder)
  return (
    <>
      {ordered.map((team) => <DefenseTeamBox key={team.teamTricode} team={team} />)}
      <BoxScoreGlossary entries={DEFENSE_GLOSSARY} />
    </>
  )
}

function DefenseTeamBox({ team }) {
  const { activeTricode } = useActiveTeam()
  const players = (team.players || []).filter((p) => {
    const m = p.statistics?.matchupMinutes
    return m && m !== '0:00' && m !== '00:00'
  })
  const teamClass = team.teamTricode === activeTricode ? 'is-active-team' : 'is-opponent'
  return (
    <section className={`boxscore-team ${teamClass}`}>
      <h2><TeamLogo tricode={team.teamTricode} size={22} /><Link to={`/${team.teamTricode}`} className="boxscore-team-section-link" title={`Open ${team.teamTricode} team page`}>{team.teamTricode}</Link></h2>
      <div className="boxscore-table-wrap">
        <table className="boxscore-table">
          <thead>
            <tr>
              <th className="col-player">Player</th>
              <th>Matchup MIN</th>
              <th>Part. Poss.</th>
              <th>Opp FG</th>
              <th>Opp FG%</th>
              <th>Opp 3PT</th>
              <th>Opp 3PT%</th>
              <th>PTS Allowed</th>
              <th>DREB</th>
              <th>Matchup AST</th>
              <th>Matchup TOV</th>
              <th>STL</th>
              <th>BLK</th>
            </tr>
          </thead>
          <tbody>
            {players.map((p) => <DefensePlayerRow key={p.personId} p={p} />)}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function DefensePlayerRow({ p }) {
  const s = p.statistics || {}
  return (
    <tr>
      <PlayerNameCell id={p.personId} name={p.nameI || p.familyName} />
      <td>{fmtMinutes(s.matchupMinutes)}</td>
      <td>{fmtFloat1(s.partialPossessions)}</td>
      <td>{fmtMA(s.matchupFieldGoalsMade, s.matchupFieldGoalsAttempted)}</td>
      <td>{fmtPct1(s.matchupFieldGoalPercentage)}</td>
      <td>{fmtMA(s.matchupThreePointersMade, s.matchupThreePointersAttempted)}</td>
      <td>{fmtPct1(s.matchupThreePointerPercentage)}</td>
      <td>{fmtInt(s.playerPoints)}</td>
      <td>{fmtInt(s.defensiveRebounds)}</td>
      <td>{fmtInt(s.matchupAssists)}</td>
      <td>{fmtInt(s.matchupTurnovers)}</td>
      <td>{fmtInt(s.steals)}</td>
      <td>{fmtInt(s.blocks)}</td>
    </tr>
  )
}

// ─── Shooting tab (BoxScorePlayerTrackV3 + BoxScoreScoringV3) ─
function ShootingView({ playerTrack, scoring, error, teamsOrder }) {
  if (error) return (
    <div className="boxscore-category-placeholder">
      <p>Shooting stats not published by NBA.com yet.</p>
      <p className="boxscore-category-placeholder-sub">
        These usually appear a few hours after the game ends — check back later today.
      </p>
    </div>
  )
  if (!playerTrack || !scoring) return <p className="boxscore-category-loading">Loading shooting stats…</p>

  // Merge the two by personId per team. PlayerTrack supplies the contested /
  // uncontested / rim-defense splits; Scoring supplies the shot-type %
  // breakdowns.
  const scoringByPid = (team) => {
    const map = new Map()
    for (const p of (team?.players || [])) map.set(p.personId, p.statistics || {})
    return map
  }
  const buildTeam = (ptTeam, scTeam) => {
    const scMap = scoringByPid(scTeam)
    const merged = (ptTeam?.players || []).map((p) => ({
      ...p,
      scoringStats: scMap.get(p.personId) || {},
    }))
    return { ...ptTeam, players: merged }
  }

  const home = buildTeam(playerTrack.homeTeam, scoring.homeTeam)
  const away = buildTeam(playerTrack.awayTeam, scoring.awayTeam)
  const ordered = orderTeams(home, away, teamsOrder)
  return (
    <>
      {ordered.map((team) => <ShootingTeamBox key={team.teamTricode} team={team} />)}
      <BoxScoreGlossary entries={SHOOTING_GLOSSARY} />
    </>
  )
}

function ShootingTeamBox({ team }) {
  const { activeTricode } = useActiveTeam()
  const players = (team.players || []).filter(playedMinutes)
  const teamClass = team.teamTricode === activeTricode ? 'is-active-team' : 'is-opponent'
  return (
    <section className={`boxscore-team ${teamClass}`}>
      <h2><TeamLogo tricode={team.teamTricode} size={22} /><Link to={`/${team.teamTricode}`} className="boxscore-team-section-link" title={`Open ${team.teamTricode} team page`}>{team.teamTricode}</Link></h2>
      <div className="boxscore-table-wrap">
        <table className="boxscore-table">
          <thead>
            <tr>
              <th className="col-player">Player</th>
              <th>MIN</th>
              <th>Contested FG</th>
              <th>Contested FG%</th>
              <th>Uncontested FG</th>
              <th>Uncontested FG%</th>
              <th>Rim FG</th>
              <th>Rim FG%</th>
              <th>% Pts Paint</th>
              <th>% Pts Mid</th>
              <th>% Pts 3PT</th>
              <th>% Asst FGM</th>
            </tr>
          </thead>
          <tbody>
            {players.map((p) => <ShootingPlayerRow key={p.personId} p={p} />)}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function ShootingPlayerRow({ p }) {
  const s = p.statistics || {}
  const sc = p.scoringStats || {}
  return (
    <tr>
      <PlayerNameCell id={p.personId} name={p.nameI || p.familyName} />
      <td>{fmtMinutes(s.minutes)}</td>
      <td>{fmtMA(s.contestedFieldGoalsMade, s.contestedFieldGoalsAttempted)}</td>
      <td>{fmtPct1(s.contestedFieldGoalPercentage)}</td>
      <td>{fmtMA(s.uncontestedFieldGoalsMade, s.uncontestedFieldGoalsAttempted)}</td>
      <td>{fmtPct1(s.uncontestedFieldGoalsPercentage)}</td>
      <td>{fmtMA(s.defendedAtRimFieldGoalsMade, s.defendedAtRimFieldGoalsAttempted)}</td>
      <td>{fmtPct1(s.defendedAtRimFieldGoalPercentage)}</td>
      <td>{fmtPct1(sc.percentagePointsPaint)}</td>
      <td>{fmtPct1(sc.percentagePointsMidrange2pt)}</td>
      <td>{fmtPct1(sc.percentagePoints3pt)}</td>
      <td>{fmtPct1(sc.percentageAssistedFGM)}</td>
    </tr>
  )
}

// ─── Playmaking tab (BoxScorePlayerTrackV3) ───────────────────
function PlaymakingView({ playerTrack, error, teamsOrder }) {
  if (error) return (
    <div className="boxscore-category-placeholder">
      <p>Playmaking stats not published by NBA.com yet.</p>
      <p className="boxscore-category-placeholder-sub">
        These usually appear a few hours after the game ends — check back later today.
      </p>
    </div>
  )
  if (!playerTrack) return <p className="boxscore-category-loading">Loading playmaking stats…</p>
  const ordered = orderTeams(playerTrack.homeTeam, playerTrack.awayTeam, teamsOrder)
  return (
    <>
      {ordered.map((team) => <PlaymakingTeamBox key={team.teamTricode} team={team} />)}
      <BoxScoreGlossary entries={PLAYMAKING_GLOSSARY} />
    </>
  )
}

function PlaymakingTeamBox({ team }) {
  const { activeTricode } = useActiveTeam()
  const players = (team.players || []).filter(playedMinutes)
  const teamClass = team.teamTricode === activeTricode ? 'is-active-team' : 'is-opponent'
  return (
    <section className={`boxscore-team ${teamClass}`}>
      <h2><TeamLogo tricode={team.teamTricode} size={22} /><Link to={`/${team.teamTricode}`} className="boxscore-team-section-link" title={`Open ${team.teamTricode} team page`}>{team.teamTricode}</Link></h2>
      <div className="boxscore-table-wrap">
        <table className="boxscore-table">
          <thead>
            <tr>
              <th className="col-player">Player</th>
              <th>MIN</th>
              <th>Touches</th>
              <th>Passes</th>
              <th>AST</th>
              <th>2nd AST</th>
              <th>FT AST</th>
              <th>Speed</th>
              <th>Distance</th>
            </tr>
          </thead>
          <tbody>
            {players.map((p) => <PlaymakingPlayerRow key={p.personId} p={p} />)}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function PlaymakingPlayerRow({ p }) {
  const s = p.statistics || {}
  return (
    <tr>
      <PlayerNameCell id={p.personId} name={p.nameI || p.familyName} />
      <td>{fmtMinutes(s.minutes)}</td>
      <td>{fmtInt(s.touches)}</td>
      <td>{fmtInt(s.passes)}</td>
      <td>{fmtInt(s.assists)}</td>
      <td>{fmtInt(s.secondaryAssists)}</td>
      <td>{fmtInt(s.freeThrowAssists)}</td>
      <td>{fmtFloat1(s.speed)}</td>
      <td>{fmtFloat1(s.distance)}</td>
    </tr>
  )
}
