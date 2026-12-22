/**
 * Site-wide feature flags.
 *
 * Toggle features without ripping out code. The pipeline that generates
 * the data stays running (projection_backtest, snapshot_predictions,
 * calibration aggregates, etc.) so when a flag is flipped back on,
 * the data is current and the backtest history unbroken.
 */

/**
 * Pre-game projections (team-level win prob / spread tiles, per-player
 * projection tables, calibration diagram) and the public /results view
 * that compares predictions vs actuals.
 *
 * Turned OFF Dec 22, 2026 per Kevin's decision to keep perfecting the
 * projection model in private before a paywall rollout. All projection
 * pipeline steps keep running so the predictions keep improving against
 * live games and the backtest + calibration data stays current — only
 * the frontend surfaces are hidden.
 *
 * When this flips back to true, the Game projection tiles, per-team
 * projection tables, calibration diagram collapsible, and Standings
 * dropdown Results link all return without further code changes.
 */
export const SHOW_PROJECTIONS = false
