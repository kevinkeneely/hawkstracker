/**
 * Hustle Hoops header logo — inline SVG so the basketball-as-O
 * element and the Chakra Petch text layer render together at any size.
 *
 * Height defaults to 1em so it inherits the parent font-size; pass a
 * number to fix it in pixels. Width scales automatically from the
 * 340x90 viewBox.
 *
 * Dec 21, 2026 — brand refresh (Hoops Tracker → Hustle Hoops).
 */
export default function HustleHoopsLogo({ height = 90, color = '#fff', basketballSeamColor = '#0a0a0a' }) {
  return (
    <svg
      viewBox="0 0 340 90"
      height={height}
      role="img"
      aria-label="Hustle Hoops"
      style={{ display: 'block' }}
    >
      <text x="20" y="58" style={{ fontFamily: "'Chakra Petch', sans-serif", fontWeight: 700, fontSize: '48px', fill: color }}>
        H<tspan fill="#C8102E">H</tspan>
      </text>
      <line x1="128" y1="20" x2="128" y2="66" stroke={color} strokeWidth="1.5" opacity="0.4" />
      <text x="145" y="38" style={{ fontFamily: "'Chakra Petch', sans-serif", fontWeight: 700, fontSize: '20px', fill: color, letterSpacing: '0.08em' }}>
        HUSTLE
      </text>
      <text x="145" y="64" style={{ fontFamily: "'Chakra Petch', sans-serif", fontWeight: 700, fontSize: '22px', fill: color, letterSpacing: '0.08em' }}>
        HO
      </text>
      <g transform="translate(192,56)">
        <circle r="10" fill="#C8102E" />
        <path d="M -10 0 L 10 0 M 0 -10 L 0 10" stroke={basketballSeamColor} strokeWidth="1.4" fill="none" />
        <path d="M -8 -6 Q 0 -2 8 -6 M -8 6 Q 0 2 8 6" stroke={basketballSeamColor} strokeWidth="1.4" fill="none" />
      </g>
      <text x="205" y="64" style={{ fontFamily: "'Chakra Petch', sans-serif", fontWeight: 700, fontSize: '22px', fill: color, letterSpacing: '0.08em' }}>
        PS
      </text>
    </svg>
  )
}
