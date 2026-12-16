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
  const others = (options || [])
    .filter((p) => p.id !== currentPlayerId)
    .slice()
    .sort((a, b) => (b.mpg ?? 0) - (a.mpg ?? 0))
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
