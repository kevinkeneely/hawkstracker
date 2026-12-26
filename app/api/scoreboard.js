/**
 * Vercel serverless function — NBA.com live scoreboard proxy.
 *
 * Route:  /api/scoreboard
 *
 * Why this exists: the client-side useLiveScoreboard hook can't hit
 * cdn.nba.com directly because that CDN doesn't send CORS headers —
 * browsers block the cross-origin fetch. Proxying through our own
 * Vercel function makes it a same-origin request from the browser's
 * perspective, which sidesteps CORS entirely.
 *
 * Caching: 15s edge cache. Live scores refresh fast enough that we
 * want freshness, but 15s means many simultaneous visitors share one
 * NBA upstream call per 15s window — kinder to NBA's CDN and cheaper
 * on Vercel invocations than letting every browser poll directly.
 *
 * Follows the same shape as boxscore.js — minimal browser-like
 * headers, 8s timeout under Vercel's 10s maxDuration, errors not
 * cached so retries can succeed.
 */

const NBA_URL = 'https://cdn.nba.com/static/json/liveData/scoreboard/todaysScoreboard_00.json'

// Minimal headers — the cdn.nba.com liveData endpoint is a pure CDN
// (not stats.nba.com's API), so it tends to be LESS tolerant of
// browser-fingerprinting headers, not more. Our first attempt copied
// the boxscore.js header set wholesale and got 403; stripping Referer
// and the Sec-Ch-Ua fingerprint headers and keeping only a plain
// User-Agent + Accept is what NBA.com's own site sends when its JS
// fetches this file. If this still 403s, the block is IP-based
// (cloud-provider range) and no header tweak will help — we pivot
// to writing live-scores.json from the Python pipeline to R2.
const NBA_HEADERS = {
  'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36',
  Accept: 'application/json, text/plain, */*',
}

export default async function handler(req, res) {
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), 8000)

  try {
    const nbaRes = await fetch(NBA_URL, { headers: NBA_HEADERS, signal: controller.signal })
    clearTimeout(timeoutId)

    if (!nbaRes.ok) {
      return res.status(nbaRes.status).json({
        error: `NBA upstream returned ${nbaRes.status}`,
      })
    }

    const contentType = nbaRes.headers.get('content-type') || ''
    if (!contentType.includes('json')) {
      return res.status(503).json({
        error: 'NBA upstream returned non-JSON (likely throttled)',
      })
    }

    const data = await nbaRes.json()

    // 15s at the edge — freshness for live games without hammering NBA.
    // stale-while-revalidate lets a stale copy serve instantly while the
    // next visitor's request refreshes the cache in the background.
    res.setHeader('Cache-Control', 'public, max-age=0, s-maxage=15, stale-while-revalidate=15')
    return res.status(200).json(data)
  } catch (err) {
    clearTimeout(timeoutId)
    const isTimeout = err.name === 'AbortError'
    return res.status(isTimeout ? 504 : 502).json({
      error: isTimeout ? 'NBA upstream timed out after 8s' : 'Failed to reach NBA upstream',
      detail: err.message,
    })
  }
}
