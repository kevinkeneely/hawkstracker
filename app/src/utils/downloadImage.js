import html2canvas from 'html2canvas'

// Properties we inline on SVG elements before capture. CSS variables
// (var(--text), etc.) don't propagate through html2canvas's SVG
// serialization, so we bake in the computed values for a short moment.
const SVG_PROPS = [
  'fill', 'stroke', 'color', 'opacity', 'stroke-width',
  'stroke-dasharray', 'stroke-opacity', 'fill-opacity',
  'font-family', 'font-size', 'font-weight',
]

function inlineSvgStyles(root) {
  const saved = []
  for (const el of root.querySelectorAll('svg, svg *')) {
    const computed = window.getComputedStyle(el)
    saved.push({ el, originalStyle: el.getAttribute('style') })
    const parts = []
    for (const prop of SVG_PROPS) {
      const val = computed.getPropertyValue(prop)
      if (val && val !== 'none') parts.push(`${prop}: ${val}`)
    }
    const existing = el.getAttribute('style') || ''
    el.setAttribute('style', existing ? `${existing}; ${parts.join('; ')}` : parts.join('; '))
  }
  return saved
}

function restoreSvgStyles(saved) {
  for (const { el, originalStyle } of saved) {
    if (originalStyle == null) el.removeAttribute('style')
    else el.setAttribute('style', originalStyle)
  }
}

async function urlToDataUri(url) {
  const resp = await fetch(url)
  if (!resp.ok) throw new Error(`Failed to fetch ${url}: ${resp.status}`)
  const blob = await resp.blob()
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onloadend = () => resolve(reader.result)
    reader.onerror = reject
    reader.readAsDataURL(blob)
  })
}

export async function downloadNodeAsPng(node, filename, options = {}) {
  // options.ignoreSelector: CSS selector matching elements that should be
  // SKIPPED during capture (e.g. the Save PNG button itself, so it
  // doesn't appear in the downloaded image). Elements stay fully visible
  // in the DOM — html2canvas simply pretends they aren't there.
  const ignoreSelector = options.ignoreSelector || null
  if (!node) return
  const svgImages = Array.from(node.querySelectorAll('image'))
  const originalHrefs = svgImages.map(img => img.getAttribute('href'))
  let savedStyles = null
  try {
    // Pre-fetch SVG image srcs as data URIs so no cross-origin requests
    // happen during capture.
    await Promise.all(svgImages.map(async (img, i) => {
      const src = originalHrefs[i]
      if (!src) return
      try {
        const dataUri = await urlToDataUri(src)
        img.setAttribute('href', dataUri)
      } catch (e) {
        console.warn('Could not inline SVG image:', src, e)
      }
    }))

    // Inline computed CSS onto every SVG element so colors/strokes survive
    // html2canvas's SVG → data-URI → image rendering pipeline.
    savedStyles = inlineSvgStyles(node)

    // Dec 23, 2026: background now theme-aware. Hardcoded '#111216' (dark)
    // was baking a near-black fill into every PNG, which bled through
    // wherever DOM content didn't fully cover the capture region — most
    // visible in light mode on the Compare page (dark band at top,
    // invisible back-link text, dark frames around headshots). Reading
    // data-theme off <html> matches the capture to the user's current
    // theme. Falls back to dark to preserve prior behavior if the attr
    // is missing.
    const theme = (typeof document !== 'undefined')
      ? document.documentElement.getAttribute('data-theme')
      : null
    const bgColor = theme === 'light' ? '#d6cfc4' : '#16171d'
    const canvas = await html2canvas(node, {
      backgroundColor: bgColor,
      scale: 2,
      useCORS: false,
      logging: false,
      // Caller-supplied capture viewport. When set (e.g., Compare page
      // passing 1280 for mobile PNG capture), html2canvas renders the
      // cloned DOM at that window width, so mobile @media queries
      // don't fire and the layout matches what desktop visitors see.
      // Without this, a phone user's Save PNG captures only the ~390px
      // visible viewport, cropping scroll-hidden content.
      windowWidth: options.windowWidth,
      windowHeight: options.windowHeight,
      width: options.width,
      ignoreElements: ignoreSelector
        ? (el) => {
            try {
              return !!(el.matches && el.matches(ignoreSelector))
            } catch {
              return false
            }
          }
        : undefined,
    })
    canvas.toBlob((blob) => {
      if (!blob) throw new Error('Canvas toBlob returned null')
      const link = document.createElement('a')
      link.download = filename.endsWith('.png') ? filename : `${filename}.png`
      link.href = URL.createObjectURL(blob)
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 1000)
    })
  } catch (err) {
    console.error('Image download failed:', err)
    alert('Could not save image. Try taking a screenshot instead.')
  } finally {
    if (savedStyles) restoreSvgStyles(savedStyles)
    svgImages.forEach((img, i) => {
      if (originalHrefs[i] != null) img.setAttribute('href', originalHrefs[i])
    })
  }
}
