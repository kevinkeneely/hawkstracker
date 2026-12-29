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
    (fitted on 2025-26 in Session 3): pts_per_win=41.54, replacement=-2.0.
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

# Fitted in Session 3 via scripts/validate_him_hwins on 2025-26
# (Pearson team-sum vs actual wins = +0.970, MAE 5.88 wins).
# Applied as fixed constants across seasons; see build_him_ratings docstring.
PTS_PER_WIN = 41.54
REPLACEMENT_LEVEL = -2.0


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
    ap.add_argument("--alpha", type=float, default=2500.0)
    ap.add_argument("--half-life-days", type=float, default=540.0)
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

    # Secondary source: hawksData-{season}.json. The league-wide player_games
    # file excludes the Atlanta Hawks as of Dec 2026 (Hawks still ship through
    # the original hawks-only data pipeline). Load that file and merge name /
    # gp / min_total into our maps so Hawks players get labeled correctly in
    # the output JSON. Session 5 followup: fix build_player_games.py to
    # include ATL and remove this merge.
    hawks_path = APP_PUBLIC / f"hawksData-{season}.json"
    hawks_names: dict[int, str] = {}
    hawks_gp: dict[int, int] = {}
    hawks_mp: dict[int, float] = {}
    if hawks_path.exists():
        try:
            hawks = json.loads(hawks_path.read_text())
            for pl in hawks.get("players", []):
                pid = int(pl["id"])
                if pl.get("name"):
                    hawks_names[pid] = pl["name"]
                if pl.get("gp") is not None:
                    hawks_gp[pid] = int(pl["gp"])
                if pl.get("min_total") is not None:
                    hawks_mp[pid] = float(pl["min_total"])
            if hawks_names:
                print(f"  loaded {len(hawks_names):,} Hawks players from hawksData for name/gp/mp fallback")
        except Exception as e:
            print(f"  WARN: failed to read {hawks_path}: {e}")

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
    # Assemble output rows
    # ------------------------------------------------------------------
    # Hawks-pid set from hawksData is the source of truth for "who is a Hawk"
    # as long as build_player_games.py excludes Atlanta (Session 5 bug #8).
    # For any player in this set we force team_id=1610612737 and tricode=ATL,
    # regardless of what primary_team says. This also fixes traded Hawks
    # whose primary_team (from league player_games) now points to their new
    # team — if the Hawks still carry them in hawksData, they're a Hawk here.
    # Players NOT in hawks_pids fall back to primary_team only; no stint
    # heuristic (which generated noise from the PBP game_id bug).
    HAWKS_TID = 1610612737
    hawks_pids = set(hawks_names.keys()) | set(hawks_gp.keys()) | set(hawks_mp.keys())

    out_players = []
    hawks_forced = 0
    for _, r in ratings.iterrows():
        pid = int(r["player_id"])
        gp = int(games_played.get(pid, 0)) or hawks_gp.get(pid, 0)
        mp = float(mp_total.get(pid, 0.0)) or hawks_mp.get(pid, 0.0)
        poss = float(poss_total_by_pid.get(pid, 0.0))
        him_tot = float(r["total_impact"])
        him_off = float(r["o_impact"])
        him_def = float(r["d_impact"])
        if pid in hawks_pids:
            tid_int = HAWKS_TID
            tri = "ATL"
            hawks_forced += 1
        else:
            tid = primary_team.get(pid)
            tid_int = int(tid) if pd.notna(tid) else None
            tri = tri_by_tid.get(tid_int, "?") if tid_int is not None else "?"

        hwins = (him_tot - REPLACEMENT_LEVEL) * (poss / 100.0) / PTS_PER_WIN

        out_players.append(
            {
                "player_id": pid,
                "player_name": names_map.get(pid) or hawks_names.get(pid, str(pid)),
                "team_id": tid_int,
                "team_tricode": tri,
                "games_played": gp,
                "mp_total": mp,
                "poss_total": poss,
                "him_tot": him_tot,
                "him_off": him_off,
                "him_def": him_def,
                "hWins": hwins,
                "prior_source": r.get("prior_source", None),
                "sample_quality": sample_quality(gp),
            }
        )

    out = {
        "season": season,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fitted_params": {
            "pts_per_win": PTS_PER_WIN,
            "replacement_wins": None,  # per-player hWins; team replacement fitted separately
            "replacement_level": REPLACEMENT_LEVEL,
            "alpha": args.alpha,
            "half_life_days": args.half_life_days,
            "prior_season": args.prior_season,
            "spm_source": "spm_multiyear (trained on 2025-26 + 2026-27)",
        },
        "players": out_players,
    }

    if hawks_forced:
        print(f"  tricode forced to ATL for {hawks_forced:,} Hawks players via hawksData "
              f"— pending Session 5 player_games fix (#8)")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, separators=(",", ":")))
    size_kb = out_path.stat().st_size / 1024.0
    print(f"  wrote {out_path} ({len(out_players):,} players, {size_kb:,.1f} KB)\n")


if __name__ == "__main__":
    main()
