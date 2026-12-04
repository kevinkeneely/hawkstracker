/**
 * Vercel serverless function — NBA.com box-score proxy with edge caching.
 *
 * Route:  /api/boxscore/<gameId>/<type>
 * Types:  traditional | advanced | hustle | defensive | player-track | scoring
 *
 * Phase 2 Dec 4 ship. Replaces the Hawks-only /boxscores/<id>-<type>.json
 * static files for non-Hawks games (Hawks keeps the static path as a
 * fallback per Q4/Q5 of the scoping doc).
 *
 * Why a proxy: committing every game's 5 box score files to the repo
 * would blow past Vercel's deploy limit (~60-180MB/season). Fetching on
 * demand + edge-caching keeps the deploy tiny forever.
 *
 * Caching strategy: trust Vercel's edge cache. First request for a given
 * (gameId, type) hits NBA.com; every subsequent request within the TTL
 * hits the edge. Non-200 responses are not cached (Vercel's default).
 * V1 uses a flat 1-hour TTL for any successful response — safe for both
 * live and final games, trivial memory cost. Can split into "final = 30
 * days, live = 60s" later if we need to be more aggressive.
 */

// Allowlisted types -> NBA.com stats endpoint path.
const ENDPOINTS = {
  traditional:   'boxscoretraditionalv2',
  advanced:      'boxscoreadvancedv2',
  hustle:        'boxscorehustlev2',
  defensive:     'boxscoredefensivev2',
  'player-track':'boxscoreplayertrackv3',
  scoring:       'boxscorescoringv2',
}

// Headers copied from nba_api/stats/library/http.py STATS_HEADERS.
// NBA.com is picky — missing the Referer or User-Agent returns 403 or
// an HTML throttle page. Keep these in lockstep with the Python side
// when nba_api updates them.
const NBA_HEADERS = {
  Host: 'stats.nba.com',
  'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36',
  Accept: 'application/json, text/plain, */*',
  'Accept-Language': 'en-US,en;q=0.5',
  'Accept-Encoding': 'gzip, deflate, br',
  Connection: 'keep-alive',
  Referer: 'https://www.nba.com/',
  Pragma: 'no-cache',
  'Cache-Control': 'no-cache',
  'Sec-Ch-Ua': '"Not:A-Brand";v="99", "Google Chrome";v="145", "Chromium";v="145"',
  'Sec-Ch-Ua-Mobile': '?0',
  'Sec-Fetch-Dest': 'empty',
}

// Default query params for the v2 endpoints (none required beyond GameID
// for v3 endpoints, but v2 endpoints want the period/range defaults).
const DEFAULT_PARAMS = {
  StartPeriod: '0',
  EndPeriod:   '0',
  StartRange:  '0',
  EndRange:    '0',
  RangeType:   '0',
}

export default async function handler(req, res) {
  const { gameId, type } = req.query

  // Validate gameId shape. NBA game IDs are 10 digits like "0022600336".
  if (!gameId || !/^\d{10}$/.test(gameId)) {
    return res.status(400).json({ error: 'Invalid gameId (must be 10-digit NBA game ID)' })
  }

  // Validate type against allowlist (prevents SSRF to arbitrary NBA endpoints).
  const nbaEndpoint = ENDPOINTS[type]
  if (!nbaEndpoint) {
    return res.status(400).json({
      error: 'Invalid type',
      allowed: Object.keys(ENDPOINTS),
    })
  }

  // Build NBA.com URL.
  const params = new URLSearchParams({ GameID: gameId, ...DEFAULT_PARAMS })
  const nbaUrl = `https://stats.nba.com/stats/${nbaEndpoint}?${params}`

  try {
    const nbaRes = await fetch(nbaUrl, { headers: NBA_HEADERS })

    if (!nbaRes.ok) {
      // Don't cache error responses — next request will retry.
      return res.status(nbaRes.status).json({
        error: `NBA upstream returned ${nbaRes.status}`,
        gameId,
        type,
      })
    }

    const contentType = nbaRes.headers.get('content-type') || ''
    if (!contentType.includes('json')) {
      // NBA.com sometimes returns an HTML throttle page on heavy load.
      // Treat as a transient 503 so the client can retry; don't cache.
      return res.status(503).json({
        error: 'NBA upstream returned non-JSON (likely throttled)',
        gameId,
        type,
      })
    }

    const data = await nbaRes.json()

    // Sanity check — if the response has no result sets or an empty rowSet,
    // the game likely hasn't been played yet. Return 404, don't cache.
    const resultSets = data.resultSets || []
    const hasData = resultSets.some((rs) => (rs.rowSet || []).length > 0)
    if (!hasData) {
      return res.status(404).json({
        error: 'No box score data available (game may not have been played yet)',
        gameId,
        type,
      })
    }

    // Successful — cache at the edge for 1 hour, serve stale up to 1 day
    // while revalidating in the background. s-maxage applies to CDN /
    // shared caches (Vercel's edge); max-age=0 keeps browsers from
    // caching stale copies locally.
    res.setHeader('Cache-Control', 'public, max-age=0, s-maxage=3600, stale-while-revalidate=86400')
    return res.status(200).json(data)
  } catch (err) {
    // Network error, timeout, etc. Don't cache.
    return res.status(502).json({
      error: 'Failed to reach NBA upstream',
      gameId,
      type,
      detail: err.message,
    })
  }
}
