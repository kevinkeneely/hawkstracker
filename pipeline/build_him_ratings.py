"""
build_him_ratings.py — Production pipeline step that produces
`app/public/him-{season}.json` for the React frontend to consume.

Wraps `fit_split_prior_rapm_multiyear` (HIM v2 baseline) and emits a
per-player JSON with HIM, hWins, sample-quality, and primary team metadata.

Usage:
    python3 -m pipeline.build_him_ratings --season 2026-27 --prior-season 2025-26
    python3 -m pipeline.build_him_ratings --season 2025-26 --prior-season 2024-25

Design decisions (locked in Session 4 kickoff):
  - pts_per_win and replacement_wins are applied as fixed constants
    (re-fitted on 2025-26 for v3): pts_per_win=41.18, replacement=-2.0.
    Not re-fit per season (would require per-season validation pass).
  - Primary team per player = team with most on-floor possessions this season.
  - sample_quality thresholds: >=40 GP "full", 15-39 "partial", <15 "thin".
  - No in-pipeline filtering. Every rated player is included in the JSON.
  - Numbers stored unrounded. Display rounding happens in React.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from pipeline.nba_split_prior_rapm import fit_split_prior_rapm_multiyear
from pipeline.stint_attribution import (
    game_teams_from_schedule,
    player_team_possessions,
)

APP_PUBLIC = Path("app/public")

# Session 8 (Dec 30 2026): Calibration is now computed per-season via
# fit_hwins_calibration (reviewer's prescription). The hardcoded constants
# below are kept as fallback values only; the actual pts_per_win and
# REPLACEMENT_LEVEL used in the output are fit against the current season's
# actual team wins at each rebuild.
PTS_PER_WIN_FALLBACK = 41.18   # Pre-Session 8 constant (Night 2 ship value)
REPLACEMENT_LEVEL_FALLBACK = -2.0


def _derive_team_wins_from_pg(pg_rows: list[dict]) -> dict[int, int]:
    """Derive wins per team_id from player_games by comparing per-game team pts."""
    from collections import defaultdict
    team_pts_per_game: dict = defaultdict(lambda: defaultdict(float))
    for r in pg_rows:
        gid = r.get("game_id")
        tid = r.get("team_id")
        if gid is None or tid is None:
            continue
        team_pts_per_game[gid][tid] += float(r.get("pts", 0) or 0)
    wins: dict[int, int] = defaultdict(int)
    for gid, teams in team_pts_per_game.items():
        if len(teams) != 2:
            continue  # skip malformed games (shouldn't happen)
        winner = max(teams.items(), key=lambda kv: kv[1])[0]
        wins[winner] += 1
    return dict(wins)


def sample_quality(gp: int) -> str:
    if gp >= 40:
        return "full"
    if gp >= 15:
        return "partial"
    return "thin"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", required=True, help="e.g. 2026-27")
    ap.add_argument(
        "--prior-season",
        required=True,
        help="Prior season for Bayesian-pure feature prior, e.g. 2025-26",
    )
    ap.add_argument("--alpha", type=float, default=2500.0,
                    help="Shared Ridge alpha (legacy). Overridden by --alpha-off/--alpha-def if those are set.")
    ap.add_argument("--alpha-off", type=float, default=12000.0,
                    help="HIM v3 Night 2 (Dec 30 2026): decoupled offensive Ridge alpha. "
                         "Reviewer-picked via sweep_decoupled_alphas.py.")
    ap.add_argument("--alpha-def", type=float, default=10000.0,
                    help="HIM v3 Night 2 (Dec 30 2026): decoupled defensive Ridge alpha.")
    ap.add_argument("--half-life-days", type=float, default=30.0)  # HIM v3 Night 1: CV-tuned
    ap.add_argument("--hca-prior", type=float, default=1.25)
    ap.add_argument(
        "--out",
        default=None,
        help="Output path (default: app/public/him-{season}.json)",
    )
    args = ap.parse_args()

    season = args.season
    out_path = Path(args.out) if args.out else APP_PUBLIC / f"him-{season}.json"

    print(f"\n[build_him_ratings] season={season} prior={args.prior_season}")

    # ------------------------------------------------------------------
    # Load inputs
    # ------------------------------------------------------------------
    stints_path = APP_PUBLIC / f"stints-{season}.json"
    pg_path = APP_PUBLIC / f"player_games-{season}.json"
    stints = pd.DataFrame(json.loads(stints_path.read_text())["stints"])
    pg_rows = json.loads(pg_path.read_text())["rows"]
    player_games = pd.DataFrame(pg_rows)
    use_lev = "w_lev" in stints.columns
    print(
        f"  loaded {len(stints):,} stints, {len(player_games):,} player-games "
        f"(use_leverage={use_lev})"
    )

    # Filter stints to regular-season-only (game_id prefix "002") BEFORE the
    # HIM fit, so HIM-the-rate and hWins-the-cumulative both reflect the same
    # possessions and stay consistent with Session 3 pts_per_win calibration.
    # Drops preseason (001), All-Star (003), playoffs (004), play-in (005).
    stints_reg = stints.loc[stints["game_id"].astype(str).str.startswith("002")].reset_index(drop=True)
    dropped_stints = len(stints) - len(stints_reg)
    if dropped_stints:
        print(f"  dropped {dropped_stints:,} non-regular-season stints")
    stints = stints_reg

    # ------------------------------------------------------------------
    # Fit HIM v2
    # ------------------------------------------------------------------
    t0 = time.time()
    ratings = fit_split_prior_rapm_multiyear(
        stints,
        player_games,
        prior_season=args.prior_season,
        alpha=args.alpha,
        alpha_off=args.alpha_off,
        alpha_def=args.alpha_def,
        half_life_days=args.half_life_days,
        hca_prior=args.hca_prior,
        use_leverage=use_lev,
    )
    print(f"  fit HIM v2 in {time.time() - t0:.1f}s  ({len(ratings):,} players rated)")

    # ------------------------------------------------------------------
    # Per-player aggregates from player_games
    # ------------------------------------------------------------------
    # mp_total, games_played, primary team (team with most minutes)
    mp_by_pt = (
        player_games.groupby(["player_id", "team_id"])["mp"]
        .sum()
        .reset_index()
        .rename(columns={"mp": "mp_on_team"})
    )
    # Primary team = team_id with max mp for each player.
    primary_team = (
        mp_by_pt.sort_values("mp_on_team", ascending=False)
        .drop_duplicates("player_id", keep="first")
        .set_index("player_id")["team_id"]
    )
    mp_total = (
        player_games.groupby("player_id")["mp"].sum().rename("mp_total")
    )
    games_played = (
        player_games.groupby("player_id")["game_id"].nunique().rename("games_played")
    )
    names_map = {
        r["player_id"]: r.get("player_name") or str(r["player_id"]) for r in pg_rows
    }


    # ------------------------------------------------------------------
    # Possessions per (player, team) from stints — same method as the
    # hWins validation. Each stint attributes (home+away)/2 "effective"
    # possessions to each on-floor player so o_impact + d_impact sum
    # cleanly at team level.
    # ------------------------------------------------------------------
    game_teams_all = game_teams_from_schedule(season)
    # Filter game_teams to real NBA teams only (team_id range
    # 1610612737..1610612766). Drops phantom entries (All-Star, Rising Stars,
    # Emirates NBA Cup exhibitions, Paris/London global games).
    NBA_TID_LO, NBA_TID_HI = 1610612737, 1610612766
    def _is_nba(tid: int) -> bool:
        return NBA_TID_LO <= int(tid) <= NBA_TID_HI
    game_teams = {
        gid: (h, a) for gid, (h, a) in game_teams_all.items()
        if _is_nba(h) and _is_nba(a)
    }
    dropped_phantom = len(game_teams_all) - len(game_teams)
    if dropped_phantom:
        print(f"  dropped {dropped_phantom:,} non-NBA games from schedule")

    pt_poss = player_team_possessions(stints, game_teams)
    # NOTE: this (player, team) pair count can look inflated (3,000+ for ~500
    # players in 2026-27) because of a known bug in the PBP-era stint builder
    # — some post-Nov-17 2026 stints attach wrong game_ids, spreading a
    # player's possessions across teams they never played for. The *sum* of
    # per-team possessions per player is still correct, so poss_total (and
    # thus hWins) is unaffected. HIM is also unaffected (fit uses player IDs
    # + outcomes, not team mapping). Fix tracked for Session 5+.
    print(f"  {len(pt_poss):,} (player, team) pairs with >0 on-floor possessions")

    poss_total_by_pid: dict[int, float] = {}
    for (pid, _tid), p in pt_poss.items():
        poss_total_by_pid[pid] = poss_total_by_pid.get(pid, 0.0) + p

    # ------------------------------------------------------------------
    # Team tricodes from schedule
    # ------------------------------------------------------------------
    sched = json.loads((APP_PUBLIC / f"league_schedule-{season}.json").read_text())
    tri_by_tid: dict[int, str] = {}
    for tid_s, tinfo in sched["schedules_by_team"].items():
        tri_by_tid[int(tid_s)] = tinfo.get("team_tricode", "?")

    # ------------------------------------------------------------------
    # Session 8: build intermediate rows with HIM + poss + team, then run
    # per-season fit_hwins_calibration against this season's actual team wins
    # before computing hWins. Reviewer guardrail #1: fit per-season, never across.
    # ------------------------------------------------------------------
    pre_rows = []
    for _, r in ratings.iterrows():
        pid = int(r["player_id"])
        gp = int(games_played.get(pid, 0))
        mp = float(mp_total.get(pid, 0.0))
        poss = float(poss_total_by_pid.get(pid, 0.0))
        him_tot = float(r["total_impact"])
        him_off = float(r["o_impact"])
        him_def = float(r["d_impact"])
        tid = primary_team.get(pid)
        tid_int = int(tid) if pd.notna(tid) else None
        tri = tri_by_tid.get(tid_int, "?") if tid_int is not None else "?"
        pre_rows.append({
            "player_id": pid,
            "player_name": names_map.get(pid, str(pid)),
            "team_id": tid_int,
            "team_tricode": tri,
            "games_played": gp,
            "mp_total": mp,
            "poss_total": poss,
            "him_tot": him_tot,
            "him_off": him_off,
            "him_def": him_def,
            "prior_source": r.get("prior_source", None),
        })

    # Session 8 calibration: fit (REPLACEMENT_LEVEL, pts_per_win) against actuals.
    from scripts.session8_helpers import fit_hwins_calibration
    team_wins_by_id = _derive_team_wins_from_pg(player_games.to_dict("records"))
    # Convert to tricode-keyed dict for fit_hwins_calibration
    team_wins_by_tri = {}
    for tid_int, w in team_wins_by_id.items():
        tri = tri_by_tid.get(tid_int)
        if tri and tri != "?":
            team_wins_by_tri[tri] = w
    cal_df = pd.DataFrame(pre_rows).rename(columns={
        "him_tot": "total_impact", "poss_total": "poss",
        "mp_total": "mp", "team_tricode": "team",
    })
    cal_df = cal_df.loc[cal_df["team"].notna() & (cal_df["team"] != "?")]
    try:
        fit_repl, fit_ppw, fit_team_totals = fit_hwins_calibration(
            cal_df,
            him_col="total_impact", poss_col="poss", team_col="team",
            actual_team_wins=team_wins_by_tri,
            min_rotation_mp=200.0, repl_quantile=0.10,
        )
        fit_team_totals_m = fit_team_totals.merge(
            pd.DataFrame(list(team_wins_by_tri.items()), columns=["team", "actual"]),
            on="team",
        )
        fit_mae = float((fit_team_totals_m["pred_hwins"] - fit_team_totals_m["actual"]).abs().mean())
        fit_league_sum = float(fit_team_totals_m["pred_hwins"].sum())
        cal_source = "mode_1_actual_team_wins"
        print(f"  [calibration] REPLACEMENT_LEVEL={fit_repl:+.3f}  pts_per_win={fit_ppw:.3f}  "
              f"MAE={fit_mae:.2f}  league_sum={fit_league_sum:.1f} "
              f"(vs {sum(team_wins_by_tri.values())} actual YTD)")
    except Exception as e:
        print(f"  [calibration] FAILED — falling back to pre-Session 8 constants: {e}")
        fit_repl = REPLACEMENT_LEVEL_FALLBACK
        fit_ppw = PTS_PER_WIN_FALLBACK
        fit_mae = None
        fit_league_sum = None
        cal_source = "fallback_fixed_constants"

    # Session 8 sanity guard (reviewer Dec 30 2026): a healthy pts_per_win lies in
    # [4.0, 60.0] regardless of season length. Anything outside that range is a
    # degenerate fit (e.g., team-key mismatch produced dot(x,y) ≈ 0). Fall back
    # to pre-Session 8 constants rather than ship a nonsense calibration.
    if not (4.0 <= fit_ppw <= 60.0):
        print(f"  [calibration] WARNING: pts_per_win={fit_ppw:.3f} outside [4.0, 60.0]; "
              f"using fallback constants (sanity guard tripped)")
        fit_repl = REPLACEMENT_LEVEL_FALLBACK
        fit_ppw = PTS_PER_WIN_FALLBACK
        fit_mae = None
        fit_league_sum = None
        cal_source = "fallback_sanity_guard"

    out_players = []
    for pr in pre_rows:
        hwins = (pr["him_tot"] - fit_repl) * (pr["poss_total"] / 100.0) / fit_ppw
        out_players.append({
            **{k: pr[k] for k in ("player_id", "player_name", "team_id", "team_tricode",
                                   "games_played", "mp_total", "poss_total",
                                   "him_tot", "him_off", "him_def", "prior_source")},
            "hWins": hwins,
            "sample_quality": sample_quality(pr["games_played"]),
        })

    out = {
        "season": season,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fitted_params": {
            "pts_per_win": fit_ppw,
            "replacement_wins": None,  # per-player hWins; team replacement fitted separately
            "replacement_level": fit_repl,
            "calibration_source": cal_source,
            "calibration_mae_wins": fit_mae,
            "calibration_league_sum_pred": fit_league_sum,
            "calibration_league_sum_actual": sum(team_wins_by_tri.values()) if team_wins_by_tri else None,
            "alpha": args.alpha,
            "alpha_off": args.alpha_off,
            "alpha_def": args.alpha_def,
            "half_life_days": args.half_life_days,
            "prior_season": args.prior_season,
            "spm_source": "spm_multiyear (trained on 2025-26 + 2026-27)",
        },
        "players": out_players,
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, separators=(",", ":")))
    size_kb = out_path.stat().st_size / 1024.0
    print(f"  wrote {out_path} ({len(out_players):,} players, {size_kb:,.1f} KB)\n")


if __name__ == "__main__":
    main()
