# Post-launch follow-ups — part 2 (#41 onward)

Continuing from `post-launch-followups.md` (#1–40), which was getting too long to edit reliably. New items go here going forward so this file stays lean. Same format and conventions.

**Status as of Dec 7, 2026:** Part 1 remains canonical for #1–40. Part 2 (this file) opens with #41.

---

## 41. Pregame previews for non-Hawks upcoming games — OPEN (opened Dec 7, 2026)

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

## See also

- `post-launch-followups.md` — part 1, items #1–40 (currently still in the claude.ai Project; migration to this repo planned per the `docs/post-launch-followups.md` stub)
- `docs/pretipoff-snapshot-plan.md` — #22 Phase 3 execution plan (shipped Dec 7)
- `docs/dnt-style-results-view-brainstorm.md` — design brainstorm for a per-game prediction-results view, pending direction decision
