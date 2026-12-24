/**
 * Shared minimum-games/minutes thresholds used to filter rate stats
 * so small-sample players don't pollute scatterplots and leaderboards.
 *
 * Change these in one place when the season matures or if an injury
 * wave is cutting too many regulars out of the sample.
 */

// Minimum season-total minutes a player must have logged to appear on
// the advanced scatterplots (Shooting, Defense, Playmaking, Hustle).
// Bumped Dec 24, 2026 from 250 → 350 as the 2026-27 season deepens.
export const SCATTER_MIN_MINUTES = 350
