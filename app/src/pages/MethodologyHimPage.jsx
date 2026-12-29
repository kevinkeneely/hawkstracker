import { Link } from 'react-router-dom'

/**
 * HIM methodology — stub for Session 4. Full writeup to come in Session 5
 * (comparison to EPM, calibration numbers, known limitations, prior_source
 * legend, Ridge compression caveat, Wemby/Curry discussion).
 *
 * For now this page gives the 3-paragraph "what is HIM" explanation and
 * owns up to the fact that the long form isn't written yet, so the "Read
 * more" link on the HIM leaderboard doesn't dead-end at a blank page.
 */
export default function MethodologyHimPage() {
  return (
    <div className="methodology-him-page" style={{ maxWidth: '720px', margin: '0 auto', padding: '1rem' }}>
      <p style={{ marginBottom: '1rem' }}>
        <Link to="/him">← Back to HIM leaderboard</Link>
      </p>

      <h1>HIM — Methodology</h1>

      <p>
        <strong>HIM (Hustle Impact Metric)</strong> measures a player's impact
        on team performance, in points per 100 possessions, after adjusting
        for teammates and opponents. It's a prior-informed regularized adjusted
        plus-minus (RAPM), split into offensive and defensive components, with
        high-leverage possessions weighted more heavily.
      </p>

      <p>
        Each player's HIM is anchored to a Bayesian prior built from their
        previous season's play and a model trained on multi-year player
        tracking data. The current season then updates that prior based on
        which lineups they appeared in and how those lineups performed.
        The result is a number that's stable for established players, adapts
        quickly to meaningful changes, and doesn't overreact to small
        samples. <strong>hWins</strong> converts HIM into cumulative wins
        above replacement using an empirically-fitted conversion factor
        (pts_per_win ≈ 41.5, replacement level = −2.0 HIM).
      </p>

      <p>
        HIM is validated against Dunks &amp; Threes EPM (Pearson correlation
        +0.499 on the top-100 players, +0.653 on the defensive side) and
        against actual team wins at the team-sum level (Pearson +0.970 on
        completed 2025-26 data). It's a real impact metric with real signal.
        It's not perfect: known limitations include compressed values at the
        top of the leaderboard (Ridge regularization), noisier numbers for
        players with fewer than 40 games, and occasional role-player
        overrating from strong-defensive-signal, low-usage archetypes.
      </p>

      <h2>Full writeup coming soon</h2>
      <p style={{ opacity: 0.75 }}>
        The complete methodology page — including a legend for the sample-quality
        indicators, EPM comparison deep-dive, calibration details, and the
        story of how HIM's design evolved through v0, v1 and v2 — is being
        written. Check back shortly.
      </p>
    </div>
  )
}
