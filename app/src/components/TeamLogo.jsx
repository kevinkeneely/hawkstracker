/**
 * TeamLogo — small NBA team logo image sourced from NBA.com's CDN.
 *
 * Opened Dec 8, 2026 as a shared component so Standings, Results,
 * BoxScorePage, TeamHomePage, and the TeamPicker dropdown all render
 * logos consistently. Matches the pattern Dunks & Threes + databallr use.
 *
 * Source: https://cdn.nba.com/logos/nba/{team_id}/primary/L/logo.svg
 * (publicly served; our footer already disclaims logos as property of
 * their respective owners).
 *
 * Usage:
 *   <TeamLogo teamId={1610612737} size={20} />                 // by team_id
 *   <TeamLogo tricode="ATL" size={20} />                        // by tricode
 *
 * Falls back to rendering nothing if the id can't be resolved or the
 * image fails to load — never blocks the surrounding text.
 */
import { useState } from 'react'
import { TRICODE_TO_TEAM_ID } from '../lib/teamIds'

const BASE = 'https://cdn.nba.com/logos/nba'

export default function TeamLogo({ teamId, tricode, size = 20, className = '' }) {
  const [failed, setFailed] = useState(false)
  const id = teamId || (tricode ? TRICODE_TO_TEAM_ID[tricode] : null)
  if (!id || failed) return null
  const px = `${size}px`
  return (
    <img
      src={`${BASE}/${id}/primary/L/logo.svg`}
      alt={tricode ? `${tricode} logo` : ''}
      width={size}
      height={size}
      loading="lazy"
      className={`team-logo ${className}`.trim()}
      style={{ width: px, height: px }}
      onError={() => setFailed(true)}
    />
  )
}
