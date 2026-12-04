/**
 * Vercel serverless function — NBA.com box-score proxy with edge caching.
 *
 * Route:  /api/boxscore?gameId=<10-digit>&type=<name>
 * Types:  traditional | advanced | hustle | defensive | player-track | scoring
 *
 * Switched from the bracket-based /api/boxscore/[gameId]/[type].js on
 * Dec 4 after that path never resolved (Vercel's functions{} glob
 * "api/**\/*.js" appears to interpret [gameId] as a minimatch
 * character class rather than a literal folder name). Query params
 * sidestep the issue entirely — one flat file, zero glob ambiguity.
 *
 * Phase 2 Dec 4 ship. Replaces the Hawks-only /boxscores/<id>-<type>.json
 * static files for non-Hawks games (Hawks keeps the static path as a
 * fallback per Q4/Q5 of the scoping doc).
 *
 * Why a proxy: committing every game's 5 box score files to the repo
 * would blow past Vercel's deploy limit (~60-180MB/season). Fetching on
 * demand + edge-caching keeps the deploy tiny forever.
 *
 * Caching: trust Vercel's edge cache. V1 uses a flat 1-hour TTL for any
 * successful response — safe for both live and final games. Non-200 /
 * non-JSON / empty responses are NOT cached so retries can succeed.
 */

const ENDPOINTS = {
  traditional:   'boxscoretraditionalv2',
  advanced:      'boxscoreadvancedv2',
  hustle:        'boxscorehustlev2',
  defensive:     'boxscoredefensivev2',
  'player-track':'boxscoreplayertrackv3',
  scoring:       'boxscorescoringv2',
}

// Minimal header set for Node fetch in a serverless context.
// Dropped from the nba_api STATS_HEADERS copy:
//   - Host: fetch sets this from the URL; explicit override confuses proxies
//   - Accept-Encoding: Node fetch may not auto-decode brotli; let Node negotiate
//   - Connection: keep-alive is meaningless for a one-shot serverless invocation
// The Dec 4 2pm 504 timeout on NBA fetch was likely one of the above — the
// equivalent Python fetch via nba_api works fine from Kevin's Mac but Vercel's
// IAD1 Node runtime behaves differently.
const NBA_HEADERS = {
  'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36',
  Accept: 'application/json, text/plain, */*',
  'Accept-Language': 'en-US,en;q=0.5',
  Referer: 'https://www.nba.com/',
  'Sec-Ch-Ua': '"Not:A-Brand";v="99", "Google Chrome";v="145", "Chromium";v="145"',
  'Sec-Ch-Ua-Mobile': '?0',
  'Sec-Fetch-Dest': 'empty',
}

const DEFAULT_PARAMS = {
  StartPeriod: '0',
  EndPeriod:   '0',
  StartRange:  '0',
  EndRange:    '0',
  RangeType:   '0',
}

export default async function handler(req, res) {
  const { gameId, type } = req.query

  if (!gameId || !/^\d{10}$/.test(gameId)) {
    return res.status(400).json({ error: 'Invalid gameId (must be 10-digit NBA game ID)' })
  }

  const nbaEndpoint = ENDPOINTS[type]
  if (!nbaEndpoint) {
    return res.status(400).json({ error: 'Invalid type', allowed: Object.keys(ENDPOINTS) })
  }

  const params = new URLSearchParams({ GameID: gameId, ...DEFAULT_PARAMS })
  const nbaUrl = `https://stats.nba.com/stats/${nbaEndpoint}?${params}`

  // 8s per-fetch timeout — fails cleanly below Vercel's 10s maxDuration
  // cap so we return a usable 504 instead of the generic Vercel timeout page.
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), 8000)

  try {
    const nbaRes = await fetch(nbaUrl, { headers: NBA_HEADERS, signal: controller.signal })
    clearTimeout(timeoutId)

    if (!nbaRes.ok) {
      return res.status(nbaRes.status).json({
        error: `NBA upstream returned ${nbaRes.status}`, gameId, type,
      })
    }

    const contentType = nbaRes.headers.get('content-type') || ''
    if (!contentType.includes('json')) {
      return res.status(503).json({
        error: 'NBA upstream returned non-JSON (likely throttled)', gameId, type,
      })
    }

    const data = await nbaRes.json()

    const resultSets = data.resultSets || []
    const hasData = resultSets.some((rs) => (rs.rowSet || []).length > 0)
    if (!hasData) {
      return res.status(404).json({
        error: 'No box score data available (game may not have been played yet)',
        gameId, type,
      })
    }

    res.setHeader('Cache-Control', 'public, max-age=0, s-maxage=3600, stale-while-revalidate=86400')
    return res.status(200).json(data)
  } catch (err) {
    clearTimeout(timeoutId)
    const isTimeout = err.name === 'AbortError'
    return res.status(isTimeout ? 504 : 502).json({
      error: isTimeout ? 'NBA upstream timed out after 8s' : 'Failed to reach NBA upstream',
      gameId, type, detail: err.message,
    })
  }
}
