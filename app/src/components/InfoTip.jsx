import { useEffect, useRef, useState } from 'react'

/**
 * InfoTip — small ⓘ info icon that toggles an explanatory panel on tap.
 *
 * Tap-to-toggle on both desktop and mobile (no hover-only behavior — hover
 * doesn't exist on touch devices, so a unified tap model keeps the UX
 * consistent). Click/tap outside the panel or press Escape to close.
 *
 * Usage:
 *   <InfoTip label="About this widget">
 *     Paragraph explaining what the widget shows.
 *   </InfoTip>
 */
export default function InfoTip({ label = 'More info', children }) {
  const [open, setOpen] = useState(false)
  const wrapRef = useRef(null)

  useEffect(() => {
    if (!open) return
    const onDocClick = (e) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) setOpen(false)
    }
    const onKey = (e) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDocClick)
    document.addEventListener('touchstart', onDocClick)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDocClick)
      document.removeEventListener('touchstart', onDocClick)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  return (
    <span className="info-tip" ref={wrapRef}>
      <button
        type="button"
        className="info-tip-btn"
        aria-label={label}
        aria-expanded={open}
        onClick={(e) => { e.stopPropagation(); setOpen((v) => !v) }}
      >
        ⓘ
      </button>
      {open && (
        <div className="info-tip-panel" role="tooltip">
          {children}
        </div>
      )}
    </span>
  )
}
