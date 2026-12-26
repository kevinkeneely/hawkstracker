import { useEffect, useRef, useState } from 'react'

/**
 * useLiveScoreboard — polls NBA.com's public today's-scoreboard JSON
 * every 30s while the page is visible. Pauses polling when the tab is
 * backgrounded (document.hidden) to save requests, resumes on focus.
 *
 * Returns { byGameId, loading, error, lastUpdated }:
 *   byGameId: Map<string, LiveGame> keyed by NBA game_id
 *   loading:  true during the initial fetch (subsequent polls don't flip it)
 *   error:    non-null string if the latest fetch failed
 *   lastUpdated: ISO timestamp of the latest successful poll
 *
 * The NBA endpoint is public + wide-CORS; we use it as a client-side
 * live data source so no server infrastructure is needed. Falls back
 * silently (returns an empty map) on any error so callers can render
 * their existing static data.
 *
 * LiveGame shape:
 *   {
 *     gameId: '0022600439',
 *     status: 1|2|3,              // 1=scheduled, 2=in progress, 3=final
 *     statusText: 'Q2 4:12' | '7:00 pm ET' | 'Final',
 *     home: { tricode, teamId, score },
 *     away: { tricode, teamId, score },
 *     period: 2,                  // current period, 0 if not started
 *     gameClock: 'PT04M12.00S' | '',
 *   }
 */
// Fetched from Cloudflare R2 — populated every 60s by
// pipeline/fetch_live_scoreboard.py on Kevin's Mac via launchd
// (scripts/launchd/com.hawkstracker.livescores.plist), 1pm-1am ET.
// NBA.com blocks Vercel's IPs for this endpoint, so a serverless
// proxy got 403s — see post-launch-followups for the TODO to move
// this off the Mac-dependent setup onto a cloud scheduler.
const ENDPOINT = 'https://pub-1576a7e81e164bd5bf0379f1754125c8.r2.dev/live/scoreboard.json'
const POLL_INTERVAL_MS = 30_000

export default function useLiveScoreboard() {
  const [byGameId, setByGameId] = useState(new Map())
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [lastUpdated, setLastUpdated] = useState(null)
  const timerRef = useRef(null)
  const inFlightRef = useRef(false)

  useEffect(() => {
    let cancelled = false

    const fetchOnce = async () => {
      if (inFlightRef.current) return
      inFlightRef.current = true
      try {
        const r = await fetch(ENDPOINT, { cache: 'no-store' })
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        const d = await r.json()
        if (cancelled) return
        const games = d?.scoreboard?.games || []
        const map = new Map()
        for (const g of games) {
          map.set(g.gameId, {
            gameId: g.gameId,
            status: g.gameStatus,
            statusText: g.gameStatusText,
            home: {
              tricode: g.homeTeam?.teamTricode,
              teamId: g.homeTeam?.teamId,
              score: g.homeTeam?.score ?? 0,
            },
            away: {
              tricode: g.awayTeam?.teamTricode,
              teamId: g.awayTeam?.teamId,
              score: g.awayTeam?.score ?? 0,
            },
            period: g.period || 0,
            gameClock: g.gameClock || '',
          })
        }
        setByGameId(map)
        setError(null)
        setLastUpdated(new Date().toISOString())
      } catch (e) {
        if (cancelled) return
        setError(e.message || String(e))
      } finally {
        if (!cancelled) setLoading(false)
        inFlightRef.current = false
      }
    }

    const schedule = () => {
      if (timerRef.current) clearInterval(timerRef.current)
      // Only poll while the tab is visible — pause in the background.
      if (document.hidden) return
      timerRef.current = setInterval(fetchOnce, POLL_INTERVAL_MS)
    }

    const onVisibilityChange = () => {
      if (document.hidden) {
        if (timerRef.current) { clearInterval(timerRef.current); timerRef.current = null }
      } else {
        fetchOnce()  // immediate refresh when returning to the tab
        schedule()
      }
    }

    fetchOnce()
    schedule()
    document.addEventListener('visibilitychange', onVisibilityChange)

    return () => {
      cancelled = true
      if (timerRef.current) clearInterval(timerRef.current)
      document.removeEventListener('visibilitychange', onVisibilityChange)
    }
  }, [])

  return { byGameId, loading, error, lastUpdated }
}
