# Per-game prediction results view — design brainstorm

**Opened Dec 7, 2026.** Kevin surfaced Dunks & Threes' "completed games" view (day-grouped list of finished games with final score, predicted score, win %, predicted margin distribution curve, actual-outcome marker, miss delta, per-day MAE + favorites-hit summary) and asked how we could build a legitimately better version instead of copying it.

The content below is the thinking as-shared, preserved so Kevin can come back to it and pick a direction.

---

Good constraint — differentiation should be *actual* improvement, not just repainting their UI. Let me walk through the possibilities, split into two buckets: what the view *shows* and how it *looks*.

## What it could show (content differentiation — the real moat)

D&T shows one prediction vs one outcome. We have things they don't:

1. **Prediction evolution across the day.** Because we snapshot AM, PM, and pre-tipoff, we can show how our prediction *changed* and whether the change was right — e.g., "Morning: MIL -7 (72% win). After injury report: MIL -3 (58%). Pre-tip after Giannis in: MIL -6 (68%). Actual: MIL by 1." Nobody shows this. It's a direct payoff of our 3-snapshot cadence and makes the honesty case visible — "we didn't pretend we knew in the morning; we updated." Genuinely harder to build, highest payoff.

2. **Per-player accuracy, not just team.** Our snapshot tracks per-player projections. Click a game row and it expands to show "nailed Dyson within 2 PTS, missed CJ by 8." D&T is team-level only. Natural fit with the per-player work we already do.

3. **Context on misses.** When we miss badly, surface *why* if we can tell: "Big miss — starting lineup changed 20 min before tip" or "Both teams rested starters." Takes misses from "we were bad" to "here's what the model didn't know." Requires joining to injury/rotation data at scoring time but all that data exists in our snapshots.

4. **Hawks lens by default.** Default to Hawks games only (with a league-wide toggle). Since this IS the Hawks Tracker, it would be odd for the first thing a visitor sees to be Suns vs Rockets. D&T is league-neutral because they have no team. We have one.

## How it could look (visual differentiation — mostly cosmetic)

5. **Bullet chart instead of density curve.** D&T draws a smooth probability density. We'd draw a horizontal bar showing the 80% prediction interval (p10→p90 from our Phase 7 backtest) with a tick for the predicted mean and a different-shape marker for the actual outcome. Reads as "we expected this range; it landed here" rather than "here's a probability shape" — more legible at small sizes, more honest about the interval shape, and visually quite different from D&T's curve. We also already compute p10/p90 for the uncertainty bands shipped in #25, so the data's there.

6. **Vertical layout per game, not table rows.** Instead of D&T's horizontal table, each game is a card: team names + scores on top, bullet chart filling the width, meta info (win%, miss, link) below. Cards stack vertically. Reads differently on mobile too — D&T's table squishes; cards don't.

7. **Visual language.** Our site accent is Hawks red; theirs is Celtics green. Just rendering in our palette on our background with our font differentiates most of the cosmetic read already.

## My lean

- **Must-do for real differentiation:** #1 (prediction evolution) + #5 (bullet chart over density curve). These change what the page *means*, not just how it looks.
- **Should-do:** #4 (Hawks-default toggle) — just fits the site.
- **Nice-to-have, later:** #2 (per-player expansion) and #3 (context on misses) — both worth shipping but could be v2.
- **Skip or trivial:** #6 (cards vs rows — can decide at build time, not a hard call) and #7 (palette — happens automatically from our existing CSS).

So the v1 I'd build is: **per-game list, Hawks games first, bullet chart with 80% interval + actual marker, AM/PM/pre-tip evolution shown inline (either as 3 tiny dots on the bullet or a sparkline), header with per-period calibration summary.** That's recognizable to D&T-literate visitors as "same category of tool" but reads as a legitimately deeper view, not a copy.

Want to go with that for v1, or would you shift the priorities? Also, should per-player expansion wait for v2, or is that worth including from the start?

---

## Context / dependencies

- Depends on **#22 Phase 4** (`score_predictions.mjs`) landing first — that's what joins snapshots to actual outcomes and produces `scored_predictions-<SEASON>.jsonl`.
- Depends on **#22 Phase 3** (pre-tipoff poller) running in production long enough to accumulate pre_tipoff snapshots alongside the existing AM/PM — otherwise the "evolution" story is missing its best point.
- Reshapes **#21** — originally scoped as an internal reliability diagram (predicted-win% buckets vs actual-win rate). This view answers a similar question more concretely for visitors. Likely verdict: build this view instead of a standalone reliability diagram, with a small aggregate calibration summary ("predicted vs actual over last 30 days: 73% of favorites won when we said 70-80%") as a header line above the game list.

## Open questions Kevin is thinking through

- Full priority order of the 7 options above
- Whether per-player expansion (option 2) ships in v1 or waits for v2
- Whether this replaces #21 entirely or complements it
