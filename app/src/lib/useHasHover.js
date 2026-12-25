import { useEffect, useState } from 'react'

/**
 * useHasHover — returns true when the device has a primary pointer that
 * supports hover (mouse, trackpad), false on touch-only devices (phones,
 * most tablets).
 *
 * Uses `(hover: hover)` media query — more reliable than user-agent
 * sniffing. Recomputes on resize/media change so devices that connect a
 * mouse mid-session update correctly.
 *
 * Returns `true` on SSR / before first measurement so we never
 * optimistically disable desktop features (navigation, hover tooltips)
 * for users who DO have hover.
 */
export default function useHasHover() {
  const [hasHover, setHasHover] = useState(true)
  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return
    const mql = window.matchMedia('(hover: hover)')
    const update = () => setHasHover(mql.matches)
    update()
    // Modern browsers prefer addEventListener; Safari 13 and older need addListener
    if (mql.addEventListener) {
      mql.addEventListener('change', update)
      return () => mql.removeEventListener('change', update)
    } else {
      mql.addListener(update)
      return () => mql.removeListener(update)
    }
  }, [])
  return hasHover
}
