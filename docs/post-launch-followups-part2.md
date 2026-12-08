# Post-launch follow-ups — part 2 (#41 onward)

Continuing from `post-launch-followups.md` (#1–40), which was getting too long to edit reliably. New items go here going forward so this file stays lean. Same format and conventions.

**Status as of Dec 7, 2026:** Part 1 remains canonical for #1–40. Part 2 (this file) opens with #41.

---

## 41. Pregame previews for non-Hawks upcoming games — ✅ SHIPPED (Dec 8, 2026)

**Context:** Clicking an upcoming game from a non-Hawks team page (e.g. MIA's home page → tonight's game) shows "Box score unavailable" instead of a pregame preview. The Hawks upcoming-game preview (`UpcomingGamePrediction` + `UpcomingGamePlayerProjections`) was built during the launch arc and extended Nov 30 (#32) to include opponent projections when a Hawks game is being viewed, but there's no code path for "neither team is the Hawks."

**Verified Dec 7 during diagnosis:**
- **Completed non-Hawks box scores DO work.** R2 fetch is team-agnostic (`BLOB_BOXSCORE_BASE`), main render uses `activeTricode` throughout, schedule loader branches on active team. Spot-checked with CLE vs ORL Dec 6 (`0022601207.json`, 200 OK from R2). No work needed on the completed-game side.
- **Non-Hawks upcoming games DO NOT work.** `app/src/pages/BoxScorePage.jsx` line 209:
  ```js
  if (!box && game && game.status_code !== 3 && activeTricode === 'ATL') {
  ```
  The upcoming-preview branch is gated on Hawks being the active team. For any other team, falls through to "Box score unavailable."

**What to fix:**

1. **Remove the gate:** drop `&& activeTricode === 'ATL'` from line 209 so the upcoming branch fires for any active team on any scheduled game.
2. **Generalize the body (lines 220–249):** currently hardcodes `HAWKS_TEAM_ID` as the first team and `oppTricode="ATL"` in the second block. Needs to be:
   - First `UpcomingGamePlayerProjections`: `teamId={activeTeamId}`, `oppTricode={game.opp_tricode}`, `teamIsHome={game.home_away === 'home'}`
   - Second `UpcomingGamePlayerProjections`: `teamId={TRICODE_TO_TEAM_ID[game.opp_tricode]}`, `oppTricode={activeTricode}`, `teamIsHome={game.home_away === 'away'}`
3. **UpcomingGamePrediction:** currently takes `oppTricode` + `hawksAreHome` + `gameDate`. Need to generalize the "hawksAreHome" prop — probably rename or make it team-agnostic (`activeIsHome` or pass the two teamIds explicitly). Check the component for internal hardcoded Hawks assumptions and lift them.
4. **Team labels in the header:** the `<h1>` on line 219 reads `{activeTricode} {vsAt} {game.opp_tricode}` — already team-agnostic, no change.
5. **Team color accents:** Nov 30's team color bar (#32 Session 3 Step B) should pick up correctly via `teamColors.js` since it keys off team_id.

**Verification plan:**

- Non-Hawks team, upcoming game → preview renders with both teams' projections, team colors, win prob (e.g. load MIA home page → click tonight's MIA vs opponent chip → should see preview matching the Hawks pattern but with MIA as "active" team)
- Hawks team, upcoming game → unchanged from today (Hawks are the active team → same render as before)
- Non-Hawks team, completed game → still works (A was verified fine; just confirm no regression)
- Hawks team, completed game → still works (no regression)

**Scope:** ~30-45 min of focused work. Single file edit + build check + eyeball four scenarios above.

**Priority:** Medium. Fills a visible user-facing gap on every non-Hawks team page's upcoming games. Not blocking anything else.

**Dependencies:** None new — all components (`UpcomingGamePrediction`, `UpcomingGamePlayerProjections`, `projectRoster`, `predictGame`, `teamColors`) were made team-generic during the #32 league-wide pivot, so this is really just rewiring the BoxScorePage conditional to use that generic capability for non-Hawks matchups.

---



### Ship note (Dec 8, 2026)

Shipped per the plan above. BoxScorePage.jsx line 215 (previously 209) — removed the `activeTricode === 'ATL'` gate and generalized the body to use `activeTeamId` + `activeTricode` throughout. The first `UpcomingGamePlayerProjections` now passes `teamId={activeTeamId}`, the second (opp side) passes `oppTricode={activeTricode}`. `UpcomingGamePrediction` already accepted a `teamId` prop (added during the Nov 30 #32 league-wide pivot), so it just needed the arg wired through. `game.home_away` is from the active team's perspective in `league_schedule`'s per-team shape, so the home/away mapping is correct for any active team without further rewiring.

Verified build clean. No regression on Hawks upcoming games (same props now derived from activeTeamId which equals HAWKS_TEAM_ID when active team is Hawks). No regression on completed box scores (unchanged — the branch sits below the box-not-found fallback).

Unblocks: clicking an upcoming game chip from any team's page now shows a real preview instead of "Box score unavailable."

---

## 42. Results page — v1 of the D&T-style per-game results view — ✅ SHIPPED (Dec 8, 2026)

**Context:** The D&T-style view from `docs/dnt-style-results-view-brainstorm.md` shipped as v1 overnight Dec 7-8.

### Nav restructure

- "Standings" tab in top nav converted to a dropdown (matching the "More" pattern). Opens to two options: Standings + Results.
- New `StandingsTab` component in `App.jsx` duplicates `MoreTab`'s viewport-positioned menu pattern so it doesn't get clipped by the horizontally-scrolling `.tabs` container on mobile. Active state covers both `/standings` and `/results`.

### Results page (`/results`)

- **Day picker** at top: `‹` arrow, calendar icon + full date, `›` arrow. Arrows page prev/next; calendar icon opens a native HTML5 date input for direct jump. Bounded by min/max dates with scored data.
- **Default landing date:** the latest date with scored games (so visitors never land on an empty future day).
- **Per-day summary line:** `N games · MAE X.X · favorite correct F/N`.
- **Each game row** shows:
  - Matchup + final score
  - Predicted score (italicized) + win %
  - **Bullet chart** — 80% prediction interval (σ=13 pts × z=1.282 ≈ ±16.6pt half-width), predicted mean tick, actual outcome diamond marker, plus evolution dots for each snapshot (am/pm/pre_tipoff color-coded) showing how our prediction changed across the day
  - Miss column — margin_miss value with ✓/✗ for favorite-called-correct
  - Click-to-expand toggle
- **Per-player expansion** (click to open): both teams' rosters side-by-side, each row showing MIN (pred/actual), Pred PTS vs Actual PTS with Δ (highlighted red when |Δ| ≥ 10), plus Reb Δ and Ast Δ. Sorted by |PTS Δ| so the biggest misses and biggest hits float to the top.
- Replayed snapshots (Phase 2 backdate) tagged with a small "replayed" pill so the visitor can tell which are reconstructed vs live.

### What differentiates us from D&T

Shipped from the brainstorm doc's "must-do for real differentiation" list:
- ✅ **Prediction evolution** on the bullet chart (am/pm/pre_tipoff dots) — direct payoff of our 3-snapshot cadence, which D&T doesn't have.
- ✅ **Bullet chart with 80% interval** instead of a smooth density curve — reads as "we expected this range; it landed here."
- ✅ **Per-player expansion** — rolled into v1 since the data was already in `scored_predictions.jsonl`.

Deferred to v2:
- Context on misses ("big miss: starting lineup changed 20 min before tip") — needs joining to injury/rotation data at scoring time.
- Hawks-first lens — Kevin chose "all games regardless of team" for v1.

### Data source + wiring

- Reads `/scored_predictions-${season}.jsonl` on mount.
- No backend changes beyond the `scored_predictions.mjs` already shipped (#22 Phase 4).
- Backfill from Phase 4 gave 169 rows across 114 games; daily cron keeps it filling forward.

### Priority on v2 refinements

**Low-medium.** The v1 covers the core user-facing use case. Context-on-misses and a Hawks-first toggle are both worth doing but neither blocks anything.

---

## See also

- `post-launch-followups.md` — part 1, items #1–40 (currently still in the claude.ai Project; migration to this repo planned per the `docs/post-launch-followups.md` stub)
- `docs/pretipoff-snapshot-plan.md` — #22 Phase 3 execution plan (shipped Dec 7)
- `docs/dnt-style-results-view-brainstorm.md` — design brainstorm for a per-game prediction-results view, pending direction decision
