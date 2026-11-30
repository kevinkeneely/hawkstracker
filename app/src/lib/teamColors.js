/**
 * Primary brand color per NBA team, keyed by NBA.com team_id.
 *
 * Source: NBA.com team pages + teamcolorcodes.com cross-check, primary
 * colors as of November 2026. Used for the full-height color accent bar
 * on each team section in the player projection tables (BoxScorePage).
 *
 * ⚠ ANNUAL MAINTENANCE: teams rebrand more often than feels true. The
 * Hawks alone have gone through Pac-Man red → torch red → current volt
 * in the last 15 years. Grizzlies did a full palette refresh in 2018,
 * Pelicans tweaked after the Hornets rename, etc. See post-launch
 * followup #33 — audit these annually before each season (September is
 * the right time, after any summer rebrands drop).
 *
 * Edge-case notes:
 * - Spurs official primary is silver (#C4CED4), which is near-invisible
 *   on the site's white background. Using their iconic secondary (black)
 *   instead for visibility; silver stays as a comment.
 * - Nets: primary is already black.
 * - Lakers: purple over gold for distinctiveness.
 */

export const TEAM_COLORS = {
  1610612737: '#E03A3E', // Atlanta Hawks — torch red
  1610612738: '#007A33', // Boston Celtics — shamrock green
  1610612739: '#860038', // Cleveland Cavaliers — wine
  1610612740: '#0C2340', // New Orleans Pelicans — navy
  1610612741: '#CE1141', // Chicago Bulls — bulls red
  1610612742: '#00538C', // Dallas Mavericks — royal blue
  1610612743: '#0E2240', // Denver Nuggets — midnight navy
  1610612744: '#1D428A', // Golden State Warriors — royal blue (gold #FFC72C clashes with our band color)
  1610612745: '#CE1141', // Houston Rockets — rockets red
  1610612746: '#C8102E', // LA Clippers — clippers red
  1610612747: '#552583', // LA Lakers — lakers purple
  1610612748: '#98002E', // Miami Heat — heat red
  1610612749: '#00471B', // Milwaukee Bucks — good land green
  1610612750: '#0C2340', // Minnesota Timberwolves — midnight navy
  1610612751: '#000000', // Brooklyn Nets — black
  1610612752: '#006BB6', // New York Knicks — knicks blue
  1610612753: '#0077C0', // Orlando Magic — magic blue
  1610612754: '#002D62', // Indiana Pacers — pacers navy
  1610612755: '#006BB6', // Philadelphia 76ers — sixers blue
  1610612756: '#1D1160', // Phoenix Suns — suns purple
  1610612757: '#E03A3E', // Portland Trail Blazers — blazers red
  1610612758: '#5A2D81', // Sacramento Kings — kings purple
  1610612759: '#000000', // San Antonio Spurs — black (official primary silver #C4CED4 is unreadable on white)
  1610612760: '#007AC1', // Oklahoma City Thunder — thunder blue
  1610612761: '#CE1141', // Toronto Raptors — raptors red
  1610612762: '#002B5C', // Utah Jazz — jazz navy
  1610612763: '#5D76A9', // Memphis Grizzlies — beale street blue (2018 rebrand)
  1610612764: '#002B5C', // Washington Wizards — wizards navy
  1610612765: '#C8102E', // Detroit Pistons — pistons red
  1610612766: '#1D1160', // Charlotte Hornets — hornets purple
}

// Fallback for an unknown team id (new expansion team, data error, etc.)
// Neutral mid-gray reads correctly on both light and dark themes.
export const DEFAULT_TEAM_COLOR = '#888888'

export function colorFor(teamId) {
  return TEAM_COLORS[teamId] || DEFAULT_TEAM_COLOR
}
