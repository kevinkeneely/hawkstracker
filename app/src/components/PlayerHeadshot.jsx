/**
 * PlayerHeadshot — small NBA player headshot sourced from NBA.com's CDN.
 *
 * Opened Dec 8, 2026 as a shared component for Player Stats, Lineups
 * (On/Off only), BoxScorePage, and TrendsPage. Matches the pattern
 * TeamLogo uses for team logos.
 *
 * Source: https://cdn.nba.com/headshots/nba/latest/260x190/{player_id}.png
 * (the 260x190 variant is ~16KB vs 196KB for the full-res 1040x760; we
 * only render at 24-36px anyway, so 260px is plenty of detail at 10x the
 * network savings).
 *
 * Missing / unknown player IDs get NBA's default silhouette placeholder
 * (NBA serves a 200 with a silhouette rather than 404'ing), which reads
 * fine as a "no photo" fallback.
 *
 * Styled as a circle by default to match the shape most sports sites
 * use for inline player headshots.
 */
import { useState } from 'react'

const BASE = 'https://cdn.nba.com/headshots/nba/latest/260x190'

export default function PlayerHeadshot({ playerId, name, size = 28, className = '' }) {
  const [failed, setFailed] = useState(false)
  if (!playerId || failed) return <span className="player-headshot player-headshot-empty" style={{ width: size, height: size }} />
  return (
    <img
      src={`${BASE}/${playerId}.png`}
      alt={name ? `${name} headshot` : ''}
      width={size}
      height={size}
      loading="lazy"
      className={`player-headshot ${className}`.trim()}
      style={{ width: size, height: size }}
      onError={() => setFailed(true)}
    />
  )
}
