/**
 * NBA team tricode ↔ team_id lookups.
 *
 * The 30 team_ids are stable identifiers assigned by NBA.com and have
 * never changed — even through relocations (Seattle SuperSonics →
 * Oklahoma City Thunder in 2008 kept id 1610612760; same for the
 * Hornets ↔ Pelicans franchise moves). So this file is effectively
 * maintenance-free unless the league expands.
 *
 * Why a static map vs. deriving from league_team_stats at runtime:
 * BoxScorePage needs oppTeamId BEFORE rendering UpcomingGamePlayerProjections
 * (to pass as a prop), but that component is the one that fetches
 * league_team_stats. A hardcoded map avoids an extra page-level fetch for
 * data that never changes.
 *
 * HAWKS_TEAM_ID is exported as a convenience constant so other files don't
 * hardcode the literal 1610612737.
 */

export const HAWKS_TEAM_ID = 1610612737

export const TRICODE_TO_TEAM_ID = {
  ATL: 1610612737, // Atlanta Hawks
  BOS: 1610612738, // Boston Celtics
  CLE: 1610612739, // Cleveland Cavaliers
  NOP: 1610612740, // New Orleans Pelicans
  CHI: 1610612741, // Chicago Bulls
  DAL: 1610612742, // Dallas Mavericks
  DEN: 1610612743, // Denver Nuggets
  GSW: 1610612744, // Golden State Warriors
  HOU: 1610612745, // Houston Rockets
  LAC: 1610612746, // LA Clippers
  LAL: 1610612747, // LA Lakers
  MIA: 1610612748, // Miami Heat
  MIL: 1610612749, // Milwaukee Bucks
  MIN: 1610612750, // Minnesota Timberwolves
  BKN: 1610612751, // Brooklyn Nets
  NYK: 1610612752, // New York Knicks
  ORL: 1610612753, // Orlando Magic
  IND: 1610612754, // Indiana Pacers
  PHI: 1610612755, // Philadelphia 76ers
  PHX: 1610612756, // Phoenix Suns
  POR: 1610612757, // Portland Trail Blazers
  SAC: 1610612758, // Sacramento Kings
  SAS: 1610612759, // San Antonio Spurs
  OKC: 1610612760, // Oklahoma City Thunder
  TOR: 1610612761, // Toronto Raptors
  UTA: 1610612762, // Utah Jazz
  MEM: 1610612763, // Memphis Grizzlies
  WAS: 1610612764, // Washington Wizards
  DET: 1610612765, // Detroit Pistons
  CHA: 1610612766, // Charlotte Hornets
}

// Reverse map for id → tricode lookups.
export const TEAM_ID_TO_TRICODE = Object.fromEntries(
  Object.entries(TRICODE_TO_TEAM_ID).map(([tricode, id]) => [id, tricode])
)

export function teamIdFor(tricode) {
  return TRICODE_TO_TEAM_ID[tricode]
}

export function tricodeFor(teamId) {
  return TEAM_ID_TO_TRICODE[teamId]
}

// Team nicknames (the mascot portion of the full name). Used for the
// site title — "Lakers Tracker", "Trail Blazers Tracker" — so parsing
// from the full team_name isn't needed (and would be fragile for
// multi-word nicknames like Trail Blazers). Add a new entry if the
// league ever expands.
export const TRICODE_TO_NICKNAME = {
  ATL: 'Hawks',
  BOS: 'Celtics',
  CLE: 'Cavaliers',
  NOP: 'Pelicans',
  CHI: 'Bulls',
  DAL: 'Mavericks',
  DEN: 'Nuggets',
  GSW: 'Warriors',
  HOU: 'Rockets',
  LAC: 'Clippers',
  LAL: 'Lakers',
  MIA: 'Heat',
  MIL: 'Bucks',
  MIN: 'Timberwolves',
  BKN: 'Nets',
  NYK: 'Knicks',
  ORL: 'Magic',
  IND: 'Pacers',
  PHI: '76ers',
  PHX: 'Suns',
  POR: 'Trail Blazers',
  SAC: 'Kings',
  SAS: 'Spurs',
  OKC: 'Thunder',
  TOR: 'Raptors',
  UTA: 'Jazz',
  MEM: 'Grizzlies',
  WAS: 'Wizards',
  DET: 'Pistons',
  CHA: 'Hornets',
}

export function nicknameFor(tricode) {
  return TRICODE_TO_NICKNAME[tricode] || 'Hawks'  // Hawks as safe fallback
}

// Full "<City> <Nickname>" labels for the title subtitle and any other
// place that needs the long form. TeamPicker.jsx keeps its own local
// TEAM_LABELS for now — could be deduped to this map in a later pass.
export const TRICODE_TO_FULL_NAME = {
  ATL: 'Atlanta Hawks',
  BOS: 'Boston Celtics',
  CLE: 'Cleveland Cavaliers',
  NOP: 'New Orleans Pelicans',
  CHI: 'Chicago Bulls',
  DAL: 'Dallas Mavericks',
  DEN: 'Denver Nuggets',
  GSW: 'Golden State Warriors',
  HOU: 'Houston Rockets',
  LAC: 'LA Clippers',
  LAL: 'Los Angeles Lakers',
  MIA: 'Miami Heat',
  MIL: 'Milwaukee Bucks',
  MIN: 'Minnesota Timberwolves',
  BKN: 'Brooklyn Nets',
  NYK: 'New York Knicks',
  ORL: 'Orlando Magic',
  IND: 'Indiana Pacers',
  PHI: 'Philadelphia 76ers',
  PHX: 'Phoenix Suns',
  POR: 'Portland Trail Blazers',
  SAC: 'Sacramento Kings',
  SAS: 'San Antonio Spurs',
  OKC: 'Oklahoma City Thunder',
  TOR: 'Toronto Raptors',
  UTA: 'Utah Jazz',
  MEM: 'Memphis Grizzlies',
  WAS: 'Washington Wizards',
  DET: 'Detroit Pistons',
  CHA: 'Charlotte Hornets',
}

export function fullNameFor(tricode) {
  return TRICODE_TO_FULL_NAME[tricode] || 'Atlanta Hawks'
}
