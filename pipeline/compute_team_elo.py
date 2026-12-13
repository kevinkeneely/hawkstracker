"""
Compute per-team ELO ratings for the current season.

ELO is a sports rating system where every team starts at a baseline
(1500) and gains/loses points after each game based on:
  - who won
  - the margin of victory (blowouts move ratings more than squeakers)
  - home-court advantage (home team gets a boost in the prediction)
  - rating difference (upsets move ratings more than expected wins)

We use 538's NBA ELO methodology with one tweak:
  - K-factor: 20
  - MOV multiplier: ln(|MOV|+1) * 2.2 / (elo_diff_winner * 0.001 + 2.2)
  - Home-court adjustment: +80  (deviates from 538's +100 — HCA has shrunk)
  - Preseason carryover: 75% * last season's final + 25% * 1505

This script is IDEMPOTENT — it recomputes the full season every run
from `league_team_games-<SEASON>.json`. ~1230 games takes under a
second, so there's no need for incremental processing.

Backfill scope (Option B — see league-home-dashboard-plan.md):
  - Process 2025-26 to get real preseason ELOs for 2026-27
  - Only 2026-27 ratings are shown to users; 2025-26 is just an input

Reads:
  app/public/league_team_games-<PRIOR_SEASON>.json   (for preseason carryover)
  app/public/league_team_games-<SEASON>.json         (current season to rate)

Writes:
  app/public/team_elo_history-<SEASON>.json

Added Dec 12, 2026 as part of the league-wide home dashboard project.
Downstream consumer: TeamPowerRatings widget on the league home page.
"""

import json
import math
from datetime import datetime, timezone
from pathlib import Path

from pipeline.config import SEASON

# -----------------------------------------------------------------------------
# Tunable ELO params — change here, not inline, so retuning is one place.
# -----------------------------------------------------------------------------
K_FACTOR = 20
HOME_COURT_ADVANTAGE = 80          # ELO points added to home team's rating
                                   # ONLY when predicting win probability
BASELINE_ELO = 1500                # Where everyone starts in a flat-start season
REGRESSION_MEAN = 1505             # 538's empirical "league mean"
CARRYOVER_WEIGHT = 0.75            # 75% of last season's final, 25% toward mean

PUBLIC_DIR = Path("app/public")
OUT_PATH = PUBLIC_DIR / f"team_elo_history-{SEASON}.json"


def prior_season(season: str) -> str:
    """'2026-27' -> '2025-26'. Assumes the standard NBA season string format."""
    start_year = int(season[:4])
    return f"{start_year - 1}-{str(start_year)[-2:]}"


def expected_win_prob(elo_a: float, elo_b: float) -> float:
    """
    Standard ELO expected score for team A against team B.
    Returns a value in [0, 1] — A's probability of winning.
    """
    return 1.0 / (1.0 + 10 ** ((elo_b - elo_a) / 400.0))


def mov_multiplier(mov: int, elo_diff_winner_perspective: float) -> float:
    """
    538's MOV multiplier. `mov` is absolute margin of victory (>= 1).
    `elo_diff_winner_perspective` is winner_elo_before - loser_elo_before
    (so it's positive when the favorite won, negative on an upset).

    Blowouts move ratings more than close wins (log scale), but the
    autocorrelation term in the denominator prevents favorites from
    gaining too much just by beating bad teams by a lot.
    """
    numerator = math.log(abs(mov) + 1) * 2.2
    denominator = elo_diff_winner_perspective * 0.001 + 2.2
    return numerator / denominator


def load_games_by_date(path: Path) -> tuple[list[dict], dict[int, str]]:
    """
    Read a league_team_games file and return (games, tricodes).

    games is a flat list of unique games sorted by (date, game_id); each
    dict has: game_id, date, home_id, away_id, home_pts, away_pts, home_won.

    tricodes is {team_id: tricode}.

    Each game appears twice in the source file (once per team), so we
    dedupe by game_id and pair up the home/away rows.
    """
    data = json.loads(path.read_text())
    games_by_team = data.get("games_by_team", {})

    # Pass 1: group rows by game_id so we can see both teams' perspectives.
    rows_by_game: dict[str, list[dict]] = {}
    for team_id_str, games in games_by_team.items():
        tid = int(team_id_str)
        for g in games:
            rows_by_game.setdefault(g["game_id"], []).append({
                "team_id": tid,
                "opp_tricode": g["opp_tricode"],
                "home_away": g["home_away"],
                "pts": g["pts"],
                "opp_pts": g["opp_pts"],
                "date": g["date"],
                "won": g["won"],
            })
    # Pass B: for each team_id, learn its own tricode by looking at how
    # an OPPONENT (the other row in a shared game) refers to it.
    tricode_by_id = {}
    for game_id, rows in rows_by_game.items():
        if len(rows) != 2:
            continue  # shouldn't happen, but skip malformed
        a, b = rows
        # a's tricode is what b calls them (b's opp_tricode).
        tricode_by_id.setdefault(a["team_id"], b["opp_tricode"])
        tricode_by_id.setdefault(b["team_id"], a["opp_tricode"])

    # Now build the deduped game list with home/away resolved.
    games_out = []
    for game_id, rows in rows_by_game.items():
        if len(rows) != 2:
            continue
        home_row = next((r for r in rows if r["home_away"] == "home"), None)
        away_row = next((r for r in rows if r["home_away"] == "away"), None)
        if home_row is None or away_row is None:
            continue  # bad data, skip
        games_out.append({
            "game_id": game_id,
            "date": home_row["date"],
            "home_id": home_row["team_id"],
            "away_id": away_row["team_id"],
            "home_pts": home_row["pts"],
            "away_pts": away_row["pts"],
            "home_won": home_row["won"],
        })

    games_out.sort(key=lambda g: (g["date"], g["game_id"]))
    return games_out, tricode_by_id


def run_season(
    games: list[dict],
    starting_elos: dict[int, float],
    record_history: bool = True,
) -> tuple[dict[int, float], dict[int, list[dict]]]:
    """
    Run ELO updates through a season of games.

    Returns (final_elos, history_by_team).
    - final_elos: {team_id: final_rating}
    - history_by_team: {team_id: [per-game dict]} (empty dicts if record_history=False)
    """
    elos = dict(starting_elos)  # copy — don't mutate input
    history: dict[int, list[dict]] = {tid: [] for tid in starting_elos}

    for g in games:
        home_id = g["home_id"]
        away_id = g["away_id"]
        home_elo = elos.get(home_id, BASELINE_ELO)
        away_elo = elos.get(away_id, BASELINE_ELO)

        # Expected win probs (add HCA only to the prediction, not the rating)
        exp_home = expected_win_prob(home_elo + HOME_COURT_ADVANTAGE, away_elo)
        exp_away = 1.0 - exp_home

        # Actual outcome: 1 for win, 0 for loss (no draws in NBA)
        actual_home = 1.0 if g["home_won"] else 0.0
        actual_away = 1.0 - actual_home

        # MOV multiplier — need elo_diff from WINNER's perspective
        mov = abs(g["home_pts"] - g["away_pts"])
        if g["home_won"]:
            elo_diff_winner = (home_elo + HOME_COURT_ADVANTAGE) - away_elo
        else:
            elo_diff_winner = away_elo - (home_elo + HOME_COURT_ADVANTAGE)
        mult = mov_multiplier(mov, elo_diff_winner)

        # Standard ELO update: delta = K * mult * (actual - expected)
        home_delta = K_FACTOR * mult * (actual_home - exp_home)
        away_delta = K_FACTOR * mult * (actual_away - exp_away)

        new_home_elo = home_elo + home_delta
        new_away_elo = away_elo + away_delta

        if record_history:
            history.setdefault(home_id, []).append({
                "date": g["date"],
                "game_id": g["game_id"],
                "elo_before": round(home_elo, 2),
                "elo_after": round(new_home_elo, 2),
                "opp_id": away_id,
                "home_away": "home",
                "result": "W" if g["home_won"] else "L",
                "mov": mov if g["home_won"] else -mov,
            })
            history.setdefault(away_id, []).append({
                "date": g["date"],
                "game_id": g["game_id"],
                "elo_before": round(away_elo, 2),
                "elo_after": round(new_away_elo, 2),
                "opp_id": home_id,
                "home_away": "away",
                "result": "L" if g["home_won"] else "W",
                "mov": -mov if g["home_won"] else mov,
            })

        elos[home_id] = new_home_elo
        elos[away_id] = new_away_elo

    return elos, history


def run():
    PUBLIC_DIR.mkdir(parents=True, exist_ok=True)
    prior = prior_season(SEASON)
    prior_path = PUBLIC_DIR / f"league_team_games-{prior}.json"
    curr_path = PUBLIC_DIR / f"league_team_games-{SEASON}.json"

    if not curr_path.exists():
        print(f"[elo] no current-season game log at {curr_path}; nothing to do")
        return

    # --- Step 1: get preseason ELOs for SEASON ------------------------------
    if prior_path.exists():
        print(f"[elo] computing {prior} to derive preseason {SEASON} ELOs…")
        prior_games, prior_tricodes = load_games_by_date(prior_path)
        flat_start = {tid: BASELINE_ELO for tid in prior_tricodes}
        prior_finals, _ = run_season(prior_games, flat_start, record_history=False)
        # 538 regression: 75% of final + 25% of 1505
        preseason_elos = {
            tid: round(CARRYOVER_WEIGHT * final + (1 - CARRYOVER_WEIGHT) * REGRESSION_MEAN, 2)
            for tid, final in prior_finals.items()
        }
        print(f"[elo] regressed {len(preseason_elos)} teams toward {REGRESSION_MEAN}")
    else:
        print(f"[elo] no prior-season data at {prior_path}; starting all teams at {BASELINE_ELO}")
        preseason_elos = {}

    # --- Step 2: compute SEASON with carryover ------------------------------
    curr_games, curr_tricodes = load_games_by_date(curr_path)
    # Any team missing from preseason (expansion / new) starts at BASELINE_ELO
    start_elos = {tid: preseason_elos.get(tid, BASELINE_ELO) for tid in curr_tricodes}
    finals, history = run_season(curr_games, start_elos, record_history=True)

    # --- Step 3: write output ----------------------------------------------
    out = {
        "season": SEASON,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "params": {
            "k_factor": K_FACTOR,
            "home_court_advantage": HOME_COURT_ADVANTAGE,
            "regression_mean": REGRESSION_MEAN,
            "carryover_weight": CARRYOVER_WEIGHT,
        },
        "preseason_elos": {str(tid): elo for tid, elo in sorted(start_elos.items())},
        "current_elos": {str(tid): round(elo, 2) for tid, elo in sorted(finals.items())},
        "tricodes": {str(tid): tc for tid, tc in sorted(curr_tricodes.items())},
        "ratings_by_team": {
            str(tid): hist for tid, hist in sorted(history.items())
        },
    }
    OUT_PATH.write_text(json.dumps(out))
    game_count = sum(len(h) for h in history.values()) // 2  # halved: each game = 2 rows
    print(f"[elo] wrote {OUT_PATH} ({len(history)} teams, {game_count} games processed)")


if __name__ == "__main__":
    run()
