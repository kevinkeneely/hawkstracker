#!/bin/zsh
# Daily refresh for hawkstracker — scheduled via launchd at 2 AM ET.
# Fetches NBA.com data, transforms it, commits any changes to main.
#
# Error handling: we DO NOT use `set -e`. The pipeline has ~20 steps and
# some are independent of others (e.g. box-scores doesn't need league
# shots). A `set -e` chain means one broken step kills everything
# downstream — including the git commit — which bit on Oct 22 when
# transform_shots crashed and the entire day's data went uncommitted.
# Instead, each step runs through `run_step`, which logs failures to a
# FAILED array and keeps going. At the end we commit whatever succeeded
# and print the failure summary, then exit non-zero if anything failed
# so a monitored cron can surface it.

REPO="/Users/kevinkeneely/Projects/hawkstracker"
cd "$REPO" || { echo "FATAL: cannot cd $REPO"; exit 2; }

# ---- PATH setup for non-interactive launchd context (Dec 4, 2026 fix) ----
# launchd does not source ~/.zshrc, so nvm never initializes and `node` is
# not on PATH. This killed backtest_league_projections and
# snapshot_predictions on the 2 AM Dec 4 cron with "command not found".
# Fix: explicitly extend PATH to common install locations + source nvm
# if present. Belt + suspenders so whichever node is installed is reachable.
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if [ -s "$HOME/.nvm/nvm.sh" ]; then
    . "$HOME/.nvm/nvm.sh" >/dev/null 2>&1 || true
fi

# ---- Logging (Nov 26, 2026) -----------------------------------------------
# Capture ALL stdout + stderr to logs/daily-refresh-{am|pm}.log, appended
# per run. Added because the AM launchd job's plist had no stdout/stderr
# redirect, so weeks of AM `backtest_projections` failures had no
# diagnosable error output. Now whichever way the script runs — AM cron,
# PM cron, or a manual invocation — we get a log file to debug from.
#
# PM users get double-logging (launchd's plist also redirects to
# daily-refresh-pm.err.log); that's fine, both files get the output.
LOG_SLOT=$( [ "$(date +%H)" -lt 12 ] && echo am || echo pm )
LOG_FILE="logs/daily-refresh-${LOG_SLOT}.log"
mkdir -p logs
exec > >(tee -a "$LOG_FILE") 2>&1

echo ""
echo "=========================================="
echo "Daily refresh — $(date)"
echo "=========================================="

# ---- Branch guard (Dec 3, 2026) -------------------------------------------
# The cron commits + pushes at the end — it MUST do that on `main`, not on
# whatever branch happened to be checked out when the cron fired. This
# bit on Dec 3 2026 when the working tree was left on `league-wide` after
# Phase 1 work the night before: the AM cron silently committed to
# league-wide instead of main, and production hawkstracker.com showed
# stale data until a manual recovery. Guard against it by switching to
# main up front. If the tree has uncommitted changes, this will fail and
# the whole run aborts — next cron picks up once the tree is clean.
current_branch=$(git rev-parse --abbrev-ref HEAD)
if [ "$current_branch" != "main" ]; then
    echo "[branch-guard] on '$current_branch', switching to main..."
    git checkout main || {
        echo "[branch-guard] ABORT: cannot switch to main (likely uncommitted changes in working tree). Resolve and the next cron will succeed."
        exit 1
    }
    echo "[branch-guard] now on main."
fi

# Activate the virtual env so nba_api etc. are available
source .venv/bin/activate

# ---- Per-step error handling ----------------------------------------------
FAILED=()

run_step() {
    local name=$1
    shift
    echo ""
    echo ">>> $name"
    if "$@"; then
        echo "    OK"
    else
        echo "    FAILED (exit $?)"
        FAILED+=("$name")
    fi
}

# ---- Pipeline order --------------------------------------------------------
#
# transform.py writes hawksData-<SEASON>.json from scratch; the enrichment
# transforms below it (hustle, clutch, defensive_rates, shot_zones) add
# nested blocks to that file in-place. Running transform.py alone wipes
# those blocks, so the enrichments must come after transform.py. If you
# re-run manually, re-run the full chain in this order.

run_step fetch                        python3 -m pipeline.fetch
run_step fetch_standings              python3 -m pipeline.fetch_standings
run_step transform                    python3 -m pipeline.transform
run_step transform_team               python3 -m pipeline.transform_team
run_step transform_standings          python3 -m pipeline.transform_standings
run_step fetch_league_team_stats      python3 -m pipeline.fetch_league_team_stats
run_step fetch_league_team_games      python3 -m pipeline.fetch_league_team_games
run_step transform_league_team_stats  python3 -m pipeline.transform_league_team_stats
run_step transform_league_team_games  python3 -m pipeline.transform_league_team_games
# Team ELO ratings (Dec 12, 2026 — league-home-dashboard-plan). Reads the
# league_team_games-<SEASON>.json produced by the step above; recomputes
# full season every run (idempotent). Writes team_elo_history-<SEASON>.json.
run_step compute_team_elo            python3 -m pipeline.compute_team_elo
run_step fetch_shots                  python3 -m pipeline.fetch_shots
run_step transform_shots              python3 -m pipeline.transform_shots
run_step transform_shot_zones         python3 -m pipeline.transform_shot_zones
run_step fetch_league_shots           python3 -m pipeline.fetch_league_shots
run_step transform_league_baseline    python3 -m pipeline.transform_league_baseline
run_step transform_league_leaderboards python3 -m pipeline.transform_league_leaderboards
run_step fetch_hustle                 python3 -m pipeline.fetch_hustle
run_step fetch_league_clutch          python3 -m pipeline.fetch_league_clutch
# Phase A1 (Dec 3): league-wide season totals (PerMode=Totals). Consumed
# by transform_team_player_stats below to populate non-Hawks Player Stats
# tables' Totals view with exact per-season integers rather than ppg*gp
# estimates. One API call, league-wide.
run_step fetch_league_totals          python3 -m pipeline.fetch_league_totals
run_step transform_hustle             python3 -m pipeline.transform_hustle

# Dec 22, 2026: per-team hustle splits for mid-season-traded players.
# Reads boxScoreHustle box scores from R2 for each game each traded player
# played in, aggregates per (player, team), writes to
# app/public/hustle_splits/<team_id>-<SEASON>.json. HustleTab on
# NonHawksProfile prefers this split entry over the full-season when
# present, so Trae Young's WAS hustle view shows 5 games instead of 15.
# See post-launch-followups #47 commit 1.
run_step transform_hustle_splits      python3 -m pipeline.transform_hustle_splits
run_step transform_clutch             python3 -m pipeline.transform_clutch
run_step transform_defensive_rates    python3 -m pipeline.transform_defensive_rates

# Player career stats (B3 — milestone tracker on the Insights tab). Fetches
# PlayerCareerStats per Hawks player (~14 calls, ~15s). Transform merges
# lifetime totals + per-stat best-season rows into each player's object in
# hawksData under `career`. Must run AFTER transform.py (which writes the
# player list and would otherwise overwrite the enrichment).
run_step fetch_player_career          python3 -m pipeline.fetch_player_career
# Safety net for Career Comparison (Nov 26 #28 Traditional + #29 Advanced):
# three idempotent historical fetches. Normally all no-ops (cached locally
# after initial backfill); only fetch when a new veteran is signed and we
# don't have his past seasons yet.
run_step fetch_league_historical_base     python3 -m pipeline.fetch_league_historical
run_step fetch_league_historical_adv      python3 -m pipeline.fetch_league_historical --measure advanced
run_step fetch_team_historical            python3 -m pipeline.fetch_team_historical
run_step fetch_hustle_historical          python3 -m pipeline.fetch_hustle_historical
run_step transform_player_career      python3 -m pipeline.transform_player_career

# Triple-double counts (B3 phase 3 — Milestones to Watch widget). Pulls
# TD3 per player from the newest league_base file (already fetched by
# `fetch`) — no new API call. Must run AFTER transform.py (writes the
# player list) so there's a player object to attach td3_total to.
run_step transform_triple_doubles     python3 -m pipeline.transform_triple_doubles

# PER (Player Efficiency Rating — Hollinger's). Computed from existing
# raw league_base + team_base + team_advanced files — no new NBA.com
# fetch. Writes .per onto Hawks players and league leaderboards (league
# average = 15.00 by construction). Also renames the existing .per field
# (which was actually NBA.com's PIE value) to .pie so both metrics are
# available side-by-side in the data.
run_step transform_per                python3 -m pipeline.transform_per

# FFOS + PIS — hawkstracker-original player metrics (Nov 24, 2026). Both
# read already-transformed hawksData + league_leaderboards, so they must
# run AFTER transform_per, transform_hustle, and
# transform_league_leaderboards. See claude/advanced-metrics-plan.md
# "Hawks-tracker-original metrics" section for formulas. Both share the
# same prorated MIN qualifier that PER uses, so the three metrics have
# comparable pctile pools.
run_step transform_ffos               python3 -m pipeline.transform_ffos
run_step transform_pis                python3 -m pipeline.transform_pis
run_step transform_twi                python3 -m pipeline.transform_twi

# Advanced tracking data (Phase 1 of the Advanced Stats plan — see
# claude/advanced-stats-plan.md). Five fetches hit NBA.com tracking
# endpoints, three "transform_tracking_X" transforms publish per-season
# league JSONs under app/public/, three "transform_hawks_X_tracking"
# transforms enrich each Hawks player in hawksData with percentile-ranked
# blocks. Hawks enrichment MUST run after both the league transforms
# AND transform.py (which creates hawksData).
run_step fetch_tracking_drives           python3 -m pipeline.fetch_tracking_drives
run_step fetch_tracking_passing          python3 -m pipeline.fetch_tracking_passing
run_step fetch_tracking_possessions      python3 -m pipeline.fetch_tracking_possessions
run_step fetch_tracking_defense          python3 -m pipeline.fetch_tracking_defense
run_step fetch_tracking_shots            python3 -m pipeline.fetch_tracking_shots
run_step transform_tracking_defense      python3 -m pipeline.transform_tracking_defense
run_step transform_tracking_playmaking   python3 -m pipeline.transform_tracking_playmaking
run_step transform_tracking_shooting     python3 -m pipeline.transform_tracking_shooting
run_step transform_hawks_defense_tracking    python3 -m pipeline.transform_hawks_defense_tracking
run_step transform_hawks_playmaking_tracking python3 -m pipeline.transform_hawks_playmaking_tracking
run_step transform_hawks_shooting_tracking   python3 -m pipeline.transform_hawks_shooting_tracking

# RAPM merge — attach Hawks-only Jerry Engelmann RAPM subsets to each
# player in hawksData. MUST run AFTER every hawksData-writing step above,
# because transform.py (and the enrichment transforms) overwrite the
# player objects wholesale; if this ran earlier, the next enrichment
# would strip the rapm / rapm_history fields back off.
#
# Silently skips attachment for a player / season when the per-season
# engelmann_rapm-{window}-{season}.json isn't on disk yet, so this is
# safe to leave in the daily chain even before compute_rapm.py has been
# run for a new season.
run_step merge_rapm_into_hawksdata    python3 -m pipeline.merge_rapm_into_hawksdata

run_step fetch_schedule               python3 -m pipeline.fetch_schedule
run_step fetch_upcoming               python3 -m pipeline.fetch_upcoming
run_step transform_schedule           python3 -m pipeline.transform_schedule
run_step transform_league_schedule    python3 -m pipeline.transform_league_schedule
run_step fetch_boxscores              python3 -m pipeline.fetch_boxscores
run_step fetch_boxscore_hustle        python3 -m pipeline.fetch_boxscore_hustle
run_step fetch_boxscore_defensive     python3 -m pipeline.fetch_boxscore_defensive
run_step fetch_boxscore_player_track  python3 -m pipeline.fetch_boxscore_player_track
run_step fetch_boxscore_scoring       python3 -m pipeline.fetch_boxscore_scoring
run_step fetch_boxscore_advanced      python3 -m pipeline.fetch_boxscore_advanced

# League-wide box scores -> Vercel Blob (all 30 teams, 6 types per game).
# Added Dec 4, 2026. Runs AFTER the Hawks-only fetch_boxscore_* steps
# above so Hawks' local-disk files still land for transform_game_logs.
# Idempotent: HEADs Blob before each fetch and skips already-uploaded.
# Eventually replaces the Hawks-only scripts above, once BoxScorePage
# and transform_game_logs read from Blob instead of local disk.
run_step fetch_league_boxscores       python3 -m pipeline.fetch_league_boxscores
run_step fetch_league_pbp             python3 -m pipeline.fetch_league_pbp
run_step transform_pbp_clutch         python3 -m pipeline.transform_pbp_clutch
run_step transform_pbp_lineups        python3 -m pipeline.transform_pbp_lineups
run_step transform_pbp_team_clutch    python3 -m pipeline.transform_pbp_team_clutch
run_step transform_pbp_team_quarters  python3 -m pipeline.transform_pbp_team_quarters
run_step transform_pbp_team_sequences python3 -m pipeline.transform_pbp_team_sequences

# ---- HIM (Hustle Impact Metric) daily refit (Dec 30 2026) ----------------
# Rebuild the multi-year SPM prior and HIM ratings for the current season
# every day so the HIM tab stays current with last night's games.
# Previously HIM lagged because the refit only ran when a methodology
# change shipped; flagged Dec 30 when HIM showed 31 GP vs Player Stats'
# 32 GP the morning after games. Adds ~25-30 min to the daily run —
# fine since launchd is headless.
#
# AM slot only: ratings barely move between 2 AM and 12:30 PM, and PM
# is mostly stat-correction territory. If PM HIM freshness ever matters,
# drop the if-guard.
#
# Only refits the current season (2026-27). Historical seasons (2024-25,
# 2025-26) don't change and are refit manually if the methodology changes.
if [ "$LOG_SLOT" = "am" ]; then
    run_step build_multiyear_spm      python3 -m pipeline.build_multiyear_spm
    run_step build_him_ratings_2026   python3 -m pipeline.build_him_ratings --season 2026-27 --prior-season 2025-26
else
    echo ""
    echo ">>> build_multiyear_spm / build_him_ratings — skipped (PM slot; HIM refits AM only)"
fi

# Transform per-game box scores into the game_logs JSON the Trends tab and
# Form Watch read. Runs after all fetch_boxscore_* steps so every column
# (traditional + advanced) is available for the newest games.
run_step transform_game_logs          python3 -m pipeline.transform_game_logs

# Lineups tab feeds — league-wide lineups + on/off for all 30 teams.
# Writes app/public/lineups/<SEASON>/<TEAM_ID>/latest-{2,3,4,5}man.json
# and latest-onoff.json per team. ~4-5 min of API calls total (270 at
# 1s rate limit). Frontend LineupsPage self-fetches from these per-team
# paths via useActiveTeam.
#
# The old Hawks-only transform_lineups + transform_onoff scripts were
# removed from this chain on Dec 4 after the new league-wide pipeline
# proved stable. The scripts themselves still exist in pipeline/ for
# reference; the old /lineups/<SEASON>/latest-{2,3,4,5}man.json and
# latest-onoff.json paths are now orphaned (nothing reads them).
run_step transform_league_lineups     python3 -m pipeline.transform_league_lineups

# NBA official injury report PDF — parsed into injuries-<season>.json so
# the frontend can show a 🏥 next to inactive players' names on their
# profile. Runs after transform.py (which writes hawksData — our source
# of player-id-by-name) so the lookup is against today's roster.
run_step fetch_injury_report          python3 -m pipeline.fetch_injury_report
run_step merge_manual_injuries        python3 -m pipeline.merge_manual_injuries
run_step fetch_team_rosters           python3 -m pipeline.fetch_team_rosters
run_step transform_team_rosters       python3 -m pipeline.transform_team_rosters
# Phase A1 (Dec 3): per-team player stats files for non-Hawks Player Stats
# tab. Reads league_base + league_advanced + league_totals (fetched above)
# + league_leaderboards + team_rosters (both built above) and emits one
# app/public/team_player_stats-<TEAM_ID>-<SEASON>.json per team. Shape
# matches hawksData.players[] for the fields PlayerStatsTable reads, so
# the frontend swap in Phase A3 is a data-source change rather than a
# component rewrite. See post-launch-followups #36 for context.
# Depends on: fetch_league_totals, transform_league_leaderboards, transform_team_rosters.
run_step transform_team_player_stats  python3 -m pipeline.transform_team_player_stats

# Dec 21, 2026: per-team stat splits for mid-season-traded players.
# Reads app/public/player_game_logs/*-<SEASON>.json, aggregates each
# player's stats per team they played for (only multi-team players get
# entries), writes team_player_stats_splits-<team_id>-<season>.json.
# PlayerStatsPage.jsx merges these over the full-season entries so the
# team-scoped Player Stats tab shows Trae Young's 5 WAS games instead
# of his 15 ATL+WAS total. Per Kevin's design rule, player profile +
# Compare view continue reading only the main team_player_stats file,
# so they still show full-season. Traditional columns only (v1);
# Advanced/hustle/tracking/custom-metric splits are post-launch-followups #46.
# Dec 21, 2026 (v2): fetch per-team Advanced stats for teams with
# traded players. TeamPlayerDashboard with MeasureType=Advanced returns
# team-filtered advanced rates (USG%, AST%, TOV%, REB%, ORtg, DRtg, PACE,
# PIE) for each player's games with THAT team — exactly what we need to
# fill out the Advanced tab for traded players on team-scoped views.
# Only teams with multi-team players get fetched (~10 teams typical).
# See post-launch-followups #46 (closes Advanced scope of #42).
run_step fetch_team_advanced_splits  python3 -m pipeline.fetch_team_advanced_splits
run_step transform_team_player_stats_splits python3 -m pipeline.transform_team_player_stats_splits

# Dec 21, 2026: backfill shots for mid-season-traded players before
# the late shot-zone recompute below. transform_shots.py (early in the
# chain) only fetches shots per player keyed to their CURRENT team, so
# a traded player loses their old-team shots. This step scans player
# game logs for multi-team players, fetches the missing team(s)' shots,
# and merges them into app/public/shots/. Idempotent — players already
# backfilled are skipped. Must run BEFORE transform_shot_zones_late so
# backfilled shots flow through to zones + leaderboards automatically.
# Season derived from config.SEASON (auto-flips July 1). Pass a season
# on the CLI to backfill a prior season on purpose. See #41 for the
# original context on why this backfill exists.
run_step backfill_traded_player_shots python3 -m pipeline.backfill_traded_player_shots

# Dec 7, 2026: re-run transform_shot_zones LATE so its zone pctile
# enrichment on league_leaderboards survives the wholesale rebuilds
# upstream transforms do to that file. Early invocation above (line
# ~105) handles the hawksData.players[].zones pctiles; this late
# invocation restores the league_leaderboards.players[].zones.pctile
# fields that NonHawksProfile reads to render shot-zone bars for
# non-Hawks players. See post-launch-followups #4 (5th instance of
# wholesale-overwrite pattern).
run_step transform_shot_zones_late    python3 -m pipeline.transform_shot_zones

# Phase 7 (Nov 29): league-wide player-projection backtest + baselines.
# Replays the current projection model AND three naive baselines (season-to-
# date avg, last-10 avg, prior-season avg) against every completed NBA
# player-game this season. Writes projection_backtest-<season>.json with
# per-stat MAE per model per minutes bucket, so improvements in future
# Phases 8-9 can be measured against a real reference rather than the
# old Hawks-only 165-player-game sample.
#
# Three-step chain:
#   1. Fetch league-wide player game logs (single LeagueGameLog call,
#      player mode, returns ~6-25K player-game rows per season)
#   2. Slim raw rows into data/backtest/ (gitignored; backtest-only)
#   3. Score models league-wide and write the public backtest JSON
#
# The old Hawks-only backtest_player_projections.mjs is superseded by
# the league-wide script and no longer run from the cron.
run_step fetch_league_player_game_logs    python3 -m pipeline.fetch_league_player_game_logs
run_step transform_league_player_game_logs python3 -m pipeline.transform_league_player_game_logs
run_step transform_player_game_logs        python3 -m pipeline.transform_player_game_logs
run_step transform_team_game_logs          python3 -m pipeline.transform_team_game_logs
# Phase 9 (Nov 29): per-player per-36 priors from the prior-season game log
# (padding targets used by the live projection + the backtest). Small file
# (~75KB for ~500 players × 7 stats). Idempotent — reads the prior-season
# log, writes app/public/player_priors-<SEASON>.json. Safe to re-run daily
# even though the inputs barely change.
run_step transform_player_priors          python3 -m pipeline.transform_player_priors
run_step backtest_league_projections      node pipeline/backtest_league_player_projections.mjs

# #22 (Dec 2): snapshot every upcoming-today-or-tomorrow game's pregame
# prediction to app/public/predictions_history/<season>/<game_id>.jsonl.
# One line per cron run per game. Powers #21 calibration tracking once
# a few weeks of snapshots have accumulated. Reads from the data files
# the steps above refresh, so must run AFTER them.
run_step snapshot_predictions             node pipeline/snapshot_predictions.mjs

# #22 Phase 4 (Dec 8): join every snapshot to its actual box score and
# emit scored_predictions-<season>.jsonl — one line per (game_id, ts)
# pair. The D&T-style per-game results view and the #21 calibration
# viz both read this file. Incremental by default: skips (game_id, ts)
# pairs already in the output. Depends on fetch_league_boxscores (R2)
# + snapshot_predictions having run first, hence placement here.
run_step score_predictions                node pipeline/score_predictions.mjs

# #21 (Dec 15 PM): aggregate the scored predictions into a tiny
# per-bucket summary the frontend can fetch cheaply on every upcoming
# BoxScorePage view (full JSONL is ~3.8MB, summary is ~1KB). Depends
# on score_predictions having just updated.
run_step aggregate_calibration            node pipeline/aggregate_calibration.mjs

# ---- Commit whatever changed ----------------------------------------------
echo ""
echo "=========================================="
if [ ${#FAILED[@]} -gt 0 ]; then
    echo "WARN: ${#FAILED[@]} step(s) failed: ${FAILED[*]}"
    echo "Committing partial data anyway — some data is better than none."
    commit_tag="partial — failed: ${FAILED[*]}"
else
    echo "All steps OK"
    commit_tag=""
fi
echo "=========================================="

git add data app/public
if git diff --staged --quiet; then
    echo "No data changes today — nothing to commit."
else
    # AM/PM tag so AM vs PM runs are distinguishable in git log. Based on
    # local time (not UTC) so the label matches the slot the cron fires in.
    # Added Nov 19: pipeline now runs twice daily — 2 AM ET to catch the
    # overnight picture, 12:30 PM ET to catch late-arriving NBA.com stat
    # corrections + box-score advanced/tracking data that often isn't fully
    # cooked at 2 AM (especially after late West Coast games).
    if [ $(date +%H) -lt 12 ]; then SLOT=AM; else SLOT=PM; fi

    if [ -n "$commit_tag" ]; then
        git commit -m "Daily data refresh — $(date -u +%Y-%m-%d) ${SLOT} [$commit_tag]"
    else
        git commit -m "Daily data refresh — $(date -u +%Y-%m-%d) ${SLOT}"
    fi
    git push
    echo "Pushed to main."
fi

echo "Refresh complete."

# Exit non-zero if any step failed so a monitored cron (launchd stderr,
# future PagerDuty/webhook, etc.) can detect the problem.
if [ ${#FAILED[@]} -gt 0 ]; then
    exit 1
fi
exit 0
