/**
 * BackLink — one shared back button for pages that used to route to
 * /standings. Uses browser history (navigate(-1)) so it lands wherever
 * the user came from. Falls back to the league home when there is no
 * prior history (direct link, fresh tab), detected via React Router's
 * `location.key === 'default'` sentinel for the first history entry.
 *
 * Renders as a <button> styled to look like a link via the shared
 * .back-link class + any caller-provided className (e.g. .boxscore-back,
 * .team-home-back).
 */
import { useNavigate, useLocation } from 'react-router-dom'

export default function BackLink({ className = '', label = '← Back' }) {
  const navigate = useNavigate()
  const location = useLocation()

  function handleBack() {
    if (location.key === 'default') {
      // No prior history (direct link, fresh tab). Go to the league home
      // instead of leaving the user stranded.
      navigate('/')
    } else {
      navigate(-1)
    }
  }

  return (
    <button
      type="button"
      className={`back-link${className ? ' ' + className : ''}`}
      onClick={handleBack}
    >
      {label}
    </button>
  )
}
