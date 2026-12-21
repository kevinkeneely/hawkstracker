/**
 * Hustle Hoops header logo — wordmark only (HUSTLE / HO⚫PS).
 * HH monogram dropped Dec 21, 2026 (favicon carries it separately).
 *
 * Text fill uses the site's --text-h variable so it matches heading
 * color in both themes (near-black in light, near-white in dark).
 * Basketball stays red with dark seams in both modes.
 *
 * Layout (Dec 21, 2026):
 * - Both words at 22px for natural, matching typography
 * - HUSTLE uses textLength=85 so its horizontal span is predictable
 *   across devices (6 chars distribute the stretch across 5 gaps)
 * - HO and PS use NATURAL width (no textLength) + explicit letterSpacing
 *   that matches HUSTLE's rhythm. textLength was tried but Chrome and
 *   Safari interpret lengthAdjust="spacingAndGlyphs" differently for
 *   short 2-char strings — Chrome stretched only the gap (PS spread
 *   apart), Safari scaled glyphs too. Natural widths are consistent.
 * - HOOPS naturally spans ~55-58 units, centered under HUSTLE with
 *   even indent on both sides
 */
export default function HustleHoopsLogo() {
  const TEXT_FILL = 'var(--text-h)'
  const BIG_TEXT_STYLE = {
    fontFamily: "'Chakra Petch', sans-serif",
    fontWeight: 700,
    fontSize: '22px',
    fill: TEXT_FILL,
  }
  const HOOPS_TEXT_STYLE = {
    ...BIG_TEXT_STYLE,
    letterSpacing: '0.08em',
  }
  return (
    <svg
      viewBox="0 0 95 72"
      role="img"
      aria-label="Hustle Hoops"
      preserveAspectRatio="xMidYMid meet"
      style={{ display: 'block', width: '100%', height: 'auto' }}
    >
      <text x="5" y="38" textLength="85" lengthAdjust="spacing" style={BIG_TEXT_STYLE}>
        HUSTLE
      </text>
      <text x="17" y="64" style={HOOPS_TEXT_STYLE}>
        HO
      </text>
      <g transform="translate(47,56)">
        <circle r="10" fill="#C8102E" />
        <path d="M -10 0 L 10 0 M 0 -10 L 0 10" stroke="#0a0a0a" strokeWidth="1.4" fill="none" />
        <path d="M -8 -6 Q 0 -2 8 -6 M -8 6 Q 0 2 8 6" stroke="#0a0a0a" strokeWidth="1.4" fill="none" />
      </g>
      <text x="59" y="64" style={HOOPS_TEXT_STYLE}>
        PS
      </text>
    </svg>
  )
}
