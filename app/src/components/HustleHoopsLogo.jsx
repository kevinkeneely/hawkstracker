/**
 * Hustle Hoops header logo — wordmark only (HUSTLE / HO⚫PS).
 * HH monogram dropped Dec 21, 2026 (favicon carries it separately).
 *
 * Text fill uses the site's --text-h variable so it matches heading
 * color in both themes (near-black in light, near-white in dark).
 * Basketball stays red with dark seams in both modes.
 *
 * Height prop sets the rendered pixel height; width scales from the
 * 200x90 viewBox.
 */
export default function HustleHoopsLogo() {
  const TEXT_FILL = 'var(--text-h)'
  return (
    <svg
      viewBox="0 0 96 72"
      role="img"
      aria-label="Hustle Hoops"
      preserveAspectRatio="xMidYMid meet"
      style={{ display: 'block', width: '100%', height: 'auto' }}
    >
      <text x="5" y="38" textLength="86" lengthAdjust="spacingAndGlyphs" style={{ fontFamily: "'Chakra Petch', sans-serif", fontWeight: 700, fontSize: '22px', fill: TEXT_FILL }}>
        HUSTLE
      </text>
      <text x="5" y="64" style={{ fontFamily: "'Chakra Petch', sans-serif", fontWeight: 700, fontSize: '22px', fill: TEXT_FILL, letterSpacing: '0.08em' }}>
        HO
      </text>
      <g transform="translate(52,56)">
        <circle r="10" fill="#C8102E" />
        <path d="M -10 0 L 10 0 M 0 -10 L 0 10" stroke="#0a0a0a" strokeWidth="1.4" fill="none" />
        <path d="M -8 -6 Q 0 -2 8 -6 M -8 6 Q 0 2 8 6" stroke="#0a0a0a" strokeWidth="1.4" fill="none" />
      </g>
      <text x="65" y="64" style={{ fontFamily: "'Chakra Petch', sans-serif", fontWeight: 700, fontSize: '22px', fill: TEXT_FILL, letterSpacing: '0.08em' }}>
        PS
      </text>
    </svg>
  )
}
