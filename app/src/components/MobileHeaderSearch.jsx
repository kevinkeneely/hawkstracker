/**
 * MobileHeaderSearch — magnifying-glass icon in the mobile header
 * that expands into a floating player-search panel on tap.
 *
 * Dec 27, 2026. Desktop header already has TeamPicker + lots of nav,
 * so this is mobile-only (hidden at >=1025px via CSS). Reuses the
 * league_leaderboards players list that App.jsx already loads — no
 * extra fetch. On select, navigates to /players/:id and closes.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'

export default function MobileHeaderSearch({ players }) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const panelRef = useRef(null)
  const inputRef = useRef(null)
  const navigate = useNavigate()

  // Focus the input the moment the panel opens.
  useEffect(() => {
    if (open && inputRef.current) inputRef.current.focus()
  }, [open])

  // Close on outside click or Escape.
  useEffect(() => {
    if (!open) return
    const onDown = (e) => {
      if (panelRef.current && !panelRef.current.contains(e.target)) close()
    }
    const onKey = (e) => {
      if (e.key === 'Escape') close()
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('touchstart', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('touchstart', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  const close = () => { setOpen(false); setQuery('') }

  // Filter: case-insensitive match on name OR team tricode. Prefers
  // name-startsWith, then name-contains, then team-startsWith. Caps
  // at 8 so the dropdown stays scannable on a phone.
  const results = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q || !players?.length) return []
    const startsName = []
    const containsName = []
    const startsTeam = []
    for (const p of players) {
      const n = (p.name || '').toLowerCase()
      const t = (p.team || '').toLowerCase()
      if (n.startsWith(q)) startsName.push(p)
      else if (n.includes(q)) containsName.push(p)
      else if (t.startsWith(q)) startsTeam.push(p)
      if (startsName.length >= 8) break
    }
    return [...startsName, ...containsName, ...startsTeam].slice(0, 8)
  }, [query, players])

  const pick = (id) => {
    close()
    navigate(`/players/${id}`)
  }

  return (
    <div className="mobile-header-search" ref={panelRef}>
      <button
        type="button"
        className="mobile-header-search-btn"
        aria-label="Search players"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        {/* Magnifying glass icon — inherits currentColor so it tracks the theme */}
        <svg viewBox="0 0 24 24" width="22" height="22" fill="none"
             stroke="currentColor" strokeWidth="2" strokeLinecap="round"
             strokeLinejoin="round" aria-hidden="true">
          <circle cx="11" cy="11" r="7" />
          <line x1="21" y1="21" x2="16.65" y2="16.65" />
        </svg>
      </button>
      {open && (
        <div className="mobile-header-search-panel">
          <input
            ref={inputRef}
            type="text"
            className="mobile-header-search-input"
            placeholder="Search players…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && results[0]) pick(results[0].id)
            }}
          />
          {query.trim() && (
            <ul className="mobile-header-search-results">
              {results.length === 0 && (
                <li className="mobile-header-search-empty">No players match “{query}”.</li>
              )}
              {results.map((p) => (
                <li key={p.id}>
                  <button
                    type="button"
                    className="mobile-header-search-result"
                    onClick={() => pick(p.id)}
                  >
                    <span className="mobile-header-search-name">{p.name}</span>
                    <span className="mobile-header-search-team">{p.team}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}
