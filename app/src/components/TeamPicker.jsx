/**
 * TeamPicker — top-nav pill that shows the active team + opens a dropdown
 * of all 30 teams. Clicking a team updates the global active-team state
 * (persisted to localStorage, synced to URL).
 *
 * Phase 2 of the league-wide pivot (Dec 3, 2026). See
 * claude/league-wide-pivot-plan.md.
 *
 * Styling is intentionally minimal here — relies on classes defined in
 * index.css (.team-picker, .team-picker-menu, etc.) so it fits with the
 * existing nav aesthetics. Dark mode is handled by CSS variables.
 */

import { useEffect, useRef, useState } from 'react'
import { useActiveTeam } from '../contexts/TeamContext'
import { TRICODE_TO_TEAM_ID } from '../lib/teamIds'
import TeamLogo from './TeamLogo'

// Display-order list of teams for the dropdown. We alphabetize by tricode
// for predictability — users scanning for "LAL" don't have to parse by
// conference/division.
const TEAM_TRICODES = Object.keys(TRICODE_TO_TEAM_ID).sort()

// Hardcoded short display names so we don't have to pull in the full team
// name map. The dropdown is narrow; tricode + city is the scannable format.
// (If the plan to swap tricodes for city+team names ever comes up, change
// this one map.)
const TEAM_LABELS = {
  ATL: 'Atlanta Hawks',
  BOS: 'Boston Celtics',
  BKN: 'Brooklyn Nets',
  CHA: 'Charlotte Hornets',
  CHI: 'Chicago Bulls',
  CLE: 'Cleveland Cavaliers',
  DAL: 'Dallas Mavericks',
  DEN: 'Denver Nuggets',
  DET: 'Detroit Pistons',
  GSW: 'Golden State Warriors',
  HOU: 'Houston Rockets',
  IND: 'Indiana Pacers',
  LAC: 'LA Clippers',
  LAL: 'LA Lakers',
  MEM: 'Memphis Grizzlies',
  MIA: 'Miami Heat',
  MIL: 'Milwaukee Bucks',
  MIN: 'Minnesota Timberwolves',
  NOP: 'New Orleans Pelicans',
  NYK: 'New York Knicks',
  OKC: 'Oklahoma City Thunder',
  ORL: 'Orlando Magic',
  PHI: 'Philadelphia 76ers',
  PHX: 'Phoenix Suns',
  POR: 'Portland Trail Blazers',
  SAC: 'Sacramento Kings',
  SAS: 'San Antonio Spurs',
  TOR: 'Toronto Raptors',
  UTA: 'Utah Jazz',
  WAS: 'Washington Wizards',
}

export default function TeamPicker() {
  const { activeTricode, setActiveTeam } = useActiveTeam()
  const [open, setOpen] = useState(false)
  const containerRef = useRef(null)

  // Close on outside click.
  useEffect(() => {
    if (!open) return
    function onClick(e) {
      if (containerRef.current && !containerRef.current.contains(e.target)) {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', onClick)
    return () => document.removeEventListener('mousedown', onClick)
  }, [open])

  // Close on Escape.
  useEffect(() => {
    if (!open) return
    function onKey(e) {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open])

  function handlePick(tricode) {
    setActiveTeam(tricode)
    setOpen(false)
  }

  return (
    <div className="team-picker" ref={containerRef}>
      <button
        type="button"
        className="team-picker-button"
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="listbox"
        aria-expanded={open}
      >
        <TeamLogo tricode={activeTricode} size={18} />
        <span className="team-picker-label">{activeTricode || 'Select team'}</span>
        <span className="team-picker-caret" aria-hidden="true">▾</span>
      </button>
      {open && (
        <div className="team-picker-menu" role="listbox">
          {TEAM_TRICODES.map((tricode) => (
            <button
              key={tricode}
              type="button"
              role="option"
              aria-selected={tricode === activeTricode}
              className={`team-picker-option ${tricode === activeTricode ? 'is-active' : ''}`}
              onClick={() => handlePick(tricode)}
            >
              <TeamLogo tricode={tricode} size={22} />
              <span className="team-picker-option-tricode">{tricode}</span>
              <span className="team-picker-option-name">{TEAM_LABELS[tricode]}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
