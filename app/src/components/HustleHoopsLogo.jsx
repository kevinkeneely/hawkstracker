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
 * - HOOPS is naturally narrower (4 letters + ball) so it's indented
 *   on both sides to sit centered under HUSTLE
 * - textLength + lengthAdjust="spacing" pins the horizontal span on
 *   every device without stretching the letter shapes themselves
 *   (only inter-letter gaps adjust; glyph widths stay natural)
 * - HO and PS use textLength=29 so their internal letter gap matches
 *   HUSTLE's ~2.5-unit-per-gap spacing (natural HO at 22px is ~24
 *   units, so 29 leaves ~5 units for the gap — reads as comfortable)
 *
 * Geometry:
 *   HUSTLE span: x=5 → x=90    (center = x=47.5)
 *   HOOPS span:  x=7 → x=87    (center = x=47)    ← centered under HUSTLE
 *     HO:         x=7  → x=36
 *     Basketball: x=37 → x=57  (translate(47,56), r=10)
 *     PS:         x=58 → x=87
 */
export default function HustleHoopsLogo() {
  const TEXT_FILL = 'var(--text-h)'
  const TEXT_STYLE = {
    fontFamily: "'Chakra Petch', sans-serif",
    fontWeight: 700,
    fontSize: '22px',
    fill: TEXT_FILL,
  }
  return (
    <svg
      viewBox="0 0 95 72"
      role="img"
      aria-label="Hustle Hoops"
      preserveAspectRatio="xMidYMid meet"
      style={{ display: 'block', width: '100%', height: 'auto' }}
    >
      <text x="5" y="38" textLength="85" lengthAdjust="spacing" style={TEXT_STYLE}>
        HUSTLE
      </text>
      <text x="7" y="64" textLength="29" lengthAdjust="spacingAndGlyphs" style={TEXT_STYLE}>
        HO
      </text>
      <g transform="translate(47,56)">
        <circle r="10" fill="#C8102E" />
        <path d="M -10 0 L 10 0 M 0 -10 L 0 10" stroke="#0a0a0a" strokeWidth="1.4" fill="none" />
        <path d="M -8 -6 Q 0 -2 8 -6 M -8 6 Q 0 2 8 6" stroke="#0a0a0a" strokeWidth="1.4" fill="none" />
      </g>
      <text x="58" y="64" textLength="29" lengthAdjust="spacingAndGlyphs" style={TEXT_STYLE}>
        PS
      </text>
    </svg>
  )
}
