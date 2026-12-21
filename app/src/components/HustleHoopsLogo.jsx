/**
 * Hustle Hoops header logo — wordmark only (HUSTLE / HO⚫PS).
 * Favicon carries the HH monogram separately; dropping it here avoids
 * visual repetition and reads cleaner.
 *
 * Theme-aware: text uses currentColor so it follows the site's text
 * color — dark in light mode, white in dark mode. Basketball stays red
 * with dark seams in both modes (seams are only on the red ball, so
 * they read the same against either background).
 *
 * Height defaults to 90px; pass a number to override.
 */
export default function HustleHoopsLogo({ height = 90 }) {
  return (
    <svg
      viewBox="0 0 200 90"
      height={height}
      role="img"
      aria-label="Hustle Hoops"
      style={{ display: 'block', color: 'currentColor' }}
    >
      <text x="5" y="38" style={{ fontFamily: "'Chakra Petch', sans-serif", fontWeight: 700, fontSize: '20px', fill: 'currentColor', letterSpacing: '0.08em' }}>
        HUSTLE
      </text>
      <text x="5" y="64" style={{ fontFamily: "'Chakra Petch', sans-serif", fontWeight: 700, fontSize: '22px', fill: 'currentColor', letterSpacing: '0.08em' }}>
        HO
      </text>
      <g transform="translate(52,56)">
        <circle r="10" fill="#C8102E" />
        <path d="M -10 0 L 10 0 M 0 -10 L 0 10" stroke="#0a0a0a" strokeWidth="1.4" fill="none" />
        <path d="M -8 -6 Q 0 -2 8 -6 M -8 6 Q 0 2 8 6" stroke="#0a0a0a" strokeWidth="1.4" fill="none" />
      </g>
      <text x="65" y="64" style={{ fontFamily: "'Chakra Petch', sans-serif", fontWeight: 700, fontSize: '22px', fill: 'currentColor', letterSpacing: '0.08em' }}>
        PS
      </text>
    </svg>
  )
}
