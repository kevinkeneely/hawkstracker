/**
 * CompareSelector — "Compare with…" dropdown used on player profiles.
 *
 * Factored out of PlayerProfilePage on Dec 15, 2026 so both the Hawks
 * profile (options sourced from hawksData.players) and NonHawksProfile
 * (options sourced from league_leaderboards.players) can share the same
 * selector. Navigates to /compare/<currentId>,<pickedId> on choose.
 *
 * `options` is the array to render — one entry per selectable player.
 * Each entry: { id, name, mpg? } — mpg is optional and used only for
 * the default sort (minutes played, highest first). The current player
 * is filtered out automatically.
 */
import { useNavigate } from 'react-router-dom'
import CustomDropdown from './CustomDropdown.jsx'

export default function CompareSelector({ currentPlayerId, options, ariaLabel = 'Compare with another player' }) {
  const navigate = useNavigate()
  // Dec 16 PM (Kevin): alphabetical by last name. Standard family-name
  // sort — strip Jr./Sr./II/III/IV suffixes before picking the last token
  // so "Jaren Jackson Jr." sorts under Jackson, not Jr. localeCompare with
  // sensitivity: 'base' ignores accents so "Dončić" slots in by "Doncic".
  const SUFFIX_RE = /\s+(?:Jr\.?|Sr\.?|II|III|IV|V)$/i
  const lastName = (fullName) => {
    const stripped = (fullName || '').replace(SUFFIX_RE, '').trim()
    const parts = stripped.split(/\s+/)
    return parts[parts.length - 1] || ''
  }
  const others = (options || [])
    .filter((p) => p.id !== currentPlayerId)
    .slice()
    .sort((a, b) => lastName(a.name).localeCompare(lastName(b.name), undefined, { sensitivity: 'base' }))
  if (others.length === 0) return null
  return (
    <CustomDropdown
      className="compare-select"
      value=""
      placeholder="Compare with…"
      onChange={(otherId) => { if (otherId) navigate(`/compare/${currentPlayerId},${otherId}`) }}
      options={[{ value: '', label: 'Compare with…' }, ...others.map((p) => ({ value: String(p.id), label: p.name }))]}
      ariaLabel={ariaLabel}
      searchable
    />
  )
}
