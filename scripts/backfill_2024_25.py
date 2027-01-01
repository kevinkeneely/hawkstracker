"""
One-shot backfill of NBA 2024-25 season data needed for the multi-year
HIM v2 SPM training. Writes exclusively to local disk (no R2).

Phases (all idempotent — skips already-downloaded files):
  1. League schedule       → app/public/league_schedule-2024-25.json
  2. League team stats     → app/public/league_team_stats-2024-25.json
  3. Team rosters (30)     → data/raw/2024-25/rosters/{tid}.json
  4. Box scores per game:
       - traditional       → data/raw/league_boxscores/{gid}.json
       - advanced          → data/raw/league_boxscores/{gid}-advanced.json
       - hustle            → app/public/boxscores/{gid}-hustle.json
       - scoring           → app/public/boxscores/{gid}-scoring.json

After this completes, run these in order to get a 3-season HIM v2:
  python3 -m pipeline.transform_team_rosters --season 2024-25
  python3 -m pipeline.transform_team_game_logs --season 2024-25
  python3 -m pipeline.build_player_games --seasons 2024-25
  python3 -m pipeline.build_stints --season 2024-25
  python3 -m pipeline.build_multiyear_spm --seasons 2024-25 2025-26 2026-27
  python3 -m scripts.validate_him_v2_vs_epm --paste ~/Projects/hawkstracker/data/third-party/dt_epm_combined.txt

Scope: ~1,230 regular-season games × 4 box types = ~4,920 API calls, plus
schedule/stats/rosters. At 1s/call = ~80 min of actual API time; realistic
with retries and jitter = 90-120 min. Safe to Ctrl-C and restart — all
completed fetches are preserved.

Usage:
    python3 -m scripts.backfill_2024_25
    python3 -m scripts.backfill_2024_25 --max-games 10         # test run
    python3 -m scripts.backfill_2024_25 --skip-boxes           # just schedule+rosters
    python3 -m scripts.backfill_2024_25 --sleep 1.5            # slower pace
"""
import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from nba_api.stats.endpoints import (
    leaguegamefinder,
    leaguedashteamstats,
    commonteamroster,
    boxscoretraditionalv2,
    boxscoreadvancedv3,
    boxscorehustlev2,
    boxscorescoringv3,
)
from pipeline.fetch import TIMEOUT, fetch_with_retries

SEASON = "2024-25"
APP_PUBLIC = Path("app/public")
RAW_DIR = Path("data/raw") / SEASON
ROSTERS_DIR = RAW_DIR / "rosters"
LEAGUE_BOXES = Path("data/raw/league_boxscores")
LOCAL_BOX = APP_PUBLIC / "boxscores"

# 30 real NBA team IDs (plus-minus one around 1610612737..1610612766)
NBA_TEAM_IDS = list(range(1610612737, 1610612767))


def _safe_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


def _already_have(path: Path) -> bool:
    return path.exists() and path.stat().st_size > 100


# ─────────────────────── PHASE 1: SCHEDULE ───────────────────────

def phase_schedule(args) -> list[tuple[str, str]]:
    """Build app/public/league_schedule-2024-25.json from LeagueGameFinder.
    Returns [(game_id, game_date)] for played regular-season games."""
    out_path = APP_PUBLIC / f"league_schedule-{SEASON}.json"
    if _already_have(out_path) and not args.force_schedule:
        print(f"[1/4 schedule] already have {out_path} — using existing")
        schedule = json.loads(out_path.read_text())
    else:
        print(f"[1/4 schedule] fetching LeagueGameFinder for {SEASON}...")
        t0 = time.time()
        endpoint = fetch_with_retries(
            leaguegamefinder.LeagueGameFinder,
            season_nullable=SEASON,
            season_type_nullable="Regular Season",
            league_id_nullable="00",
            timeout=TIMEOUT,
        )
        data = json.loads(endpoint.get_json())
        rs = data["resultSets"][0]
        headers = rs["headers"]
        rows = rs["rowSet"]
        tid_idx  = headers.index("TEAM_ID")
        gid_idx  = headers.index("GAME_ID")
        date_idx = headers.index("GAME_DATE")
        name_idx = headers.index("TEAM_NAME")
        abbr_idx = headers.index("TEAM_ABBREVIATION")
        mup_idx  = headers.index("MATCHUP")
        wl_idx   = headers.index("WL")
        pts_idx  = headers.index("PTS")

        schedules_by_team: dict[str, dict] = {}
        for row in rows:
            tid = row[tid_idx]
            if tid not in NBA_TEAM_IDS:
                continue
            gid = str(row[gid_idx])
            # LeagueGameFinder returns dates like "2024-10-22"
            gdate = row[date_idx][:10] if row[date_idx] else ""
            tname = row[name_idx]
            tcode = row[abbr_idx]
            matchup = row[mup_idx] or ""
            is_home = "vs." in matchup
            # Opponent tricode is the last token of MATCHUP
            opp_tri = matchup.split()[-1] if matchup else ""
            wl = row[wl_idx]
            pts = row[pts_idx] or 0
            # status_code=3 for all historical (they're all Final)
            key = str(tid)
            schedules_by_team.setdefault(key, {
                "team_tricode": tcode, "team_name": tname, "games": [],
            })["games"].append({
                "game_id": gid, "date": gdate,
                "opp_tricode": opp_tri,
                "home_away": "home" if is_home else "away",
                "status": "Final", "status_code": 3,
                "team_score": pts, "opp_score": 0,  # opp score filled from paired row later
            })

        # Pair opponent scores (each game has 2 rows, one per team)
        for team_games in schedules_by_team.values():
            for g in team_games["games"]:
                gid = g["game_id"]
                opp_tri = g["opp_tricode"]
                # Find opponent's row for this game_id
                for other_team_games in schedules_by_team.values():
                    if other_team_games["team_tricode"] == opp_tri:
                        for og in other_team_games["games"]:
                            if og["game_id"] == gid:
                                g["opp_score"] = og["team_score"]
                                break
                        break

        schedule = {
            "season": SEASON,
            "generated_at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat() + "Z",
            "schedules_by_team": schedules_by_team,
        }
        _safe_write_json(out_path, schedule)
        print(f"  ✓ wrote {out_path} in {time.time()-t0:.1f}s "
              f"({sum(len(v['games']) for v in schedules_by_team.values()):,} team-game rows)")

    # Dedupe to a sorted (gid, date) list of unique played games
    seen = set()
    played: list[tuple[str, str]] = []
    for tid_s, tinfo in schedule.get("schedules_by_team", {}).items():
        for g in tinfo.get("games", []):
            gid = g.get("game_id")
            if gid and g.get("status_code") == 3 and gid not in seen:
                if gid[:3] == "002":  # regular season only
                    seen.add(gid)
                    played.append((gid, g.get("date", "")))
    played.sort()
    print(f"  distinct played regular-season games: {len(played):,}")
    return played


# ─────────────────────── PHASE 2: TEAM STATS ───────────────────────

def phase_team_stats(args) -> None:
    out_path = APP_PUBLIC / f"league_team_stats-{SEASON}.json"
    if _already_have(out_path):
        print(f"[2/4 team-stats] already have {out_path} — skipping")
        return
    print(f"[2/4 team-stats] fetching LeagueDashTeamStats for {SEASON}...")
    endpoint = fetch_with_retries(
        leaguedashteamstats.LeagueDashTeamStats,
        season=SEASON,
        season_type_all_star="Regular Season",
        per_mode_detailed="Totals",
        measure_type_detailed_defense="Base",
        timeout=TIMEOUT,
    )
    data = json.loads(endpoint.get_json())
    _safe_write_json(out_path, data)
    print(f"  ✓ wrote {out_path}")
    time.sleep(args.sleep)


# ─────────────────────── PHASE 3: ROSTERS ───────────────────────

def phase_rosters(args) -> None:
    ROSTERS_DIR.mkdir(parents=True, exist_ok=True)
    missing = []
    for tid in NBA_TEAM_IDS:
        p = ROSTERS_DIR / f"{tid}.json"
        if _already_have(p):
            continue
        missing.append(tid)
    print(f"[3/4 rosters] fetching {len(missing)} / {len(NBA_TEAM_IDS)} team rosters...")
    for i, tid in enumerate(missing, 1):
        p = ROSTERS_DIR / f"{tid}.json"
        try:
            ep = fetch_with_retries(
                commonteamroster.CommonTeamRoster,
                team_id=tid, season=SEASON, timeout=TIMEOUT,
            )
            _safe_write_json(p, json.loads(ep.get_json()))
            print(f"  [{i}/{len(missing)}] {tid} ✓")
        except Exception as e:
            print(f"  [{i}/{len(missing)}] {tid} FAILED: {e}")
        time.sleep(args.sleep)


# ─────────────────────── PHASE 4: BOX SCORES ───────────────────────

BOX_TYPES = [
    # (suffix, endpoint_class, target_dir)
    ("",           boxscoretraditionalv2.BoxScoreTraditionalV2,  LEAGUE_BOXES),
    ("-advanced",  boxscoreadvancedv3.BoxScoreAdvancedV3,        LEAGUE_BOXES),
    ("-hustle",    boxscorehustlev2.BoxScoreHustleV2,            LOCAL_BOX),
    ("-scoring",   boxscorescoringv3.BoxScoreScoringV3,          LOCAL_BOX),
]


def phase_boxes(args, played: list[tuple[str, str]]) -> None:
    if args.skip_boxes:
        print("[4/4 boxes] --skip-boxes set, skipping")
        return

    LEAGUE_BOXES.mkdir(parents=True, exist_ok=True)
    LOCAL_BOX.mkdir(parents=True, exist_ok=True)

    games = played[:args.max_games] if args.max_games else played
    total_targets = len(games) * len(BOX_TYPES)
    # Count what we already have
    already = 0
    pending = []
    for gid, gdate in games:
        for suffix, cls, out_dir in BOX_TYPES:
            p = out_dir / f"{gid}{suffix}.json"
            if _already_have(p):
                already += 1
            else:
                pending.append((gid, gdate, suffix, cls, out_dir))
    print(f"[4/4 boxes] {len(games):,} games × {len(BOX_TYPES)} types = {total_targets:,} targets")
    print(f"  already downloaded: {already:,}")
    print(f"  pending: {len(pending):,}  (estimated time: {len(pending) * args.sleep / 60:.0f}-{len(pending) * (args.sleep + 0.5) / 60:.0f} min)")

    if not pending:
        print("  nothing to do.")
        return

    t0 = time.time()
    failures = 0
    for i, (gid, gdate, suffix, cls, out_dir) in enumerate(pending, 1):
        p = out_dir / f"{gid}{suffix}.json"
        try:
            ep = fetch_with_retries(cls, game_id=gid, timeout=TIMEOUT)
            data = json.loads(ep.get_json())
            _safe_write_json(p, data)
        except Exception as e:
            failures += 1
            msg = str(e)[:120]
            print(f"  [{i}/{len(pending)}] {gid}{suffix} FAILED: {msg}")
        if i % 25 == 0 or i == len(pending):
            elapsed = time.time() - t0
            rate = i / elapsed
            eta = (len(pending) - i) / rate / 60
            print(f"  [{i}/{len(pending)}] done ({rate:.2f} calls/s, ETA {eta:.0f} min, failures {failures})")
        time.sleep(args.sleep)

    print(f"\n[4/4 boxes] done. elapsed {(time.time()-t0)/60:.1f} min, failures {failures}/{len(pending)}")


# ─────────────────────── MAIN ───────────────────────

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=str, default="2024-25",
                    help="NBA season like 2023-24 (default: 2024-25 — the season this script was originally written for)")
    ap.add_argument("--sleep", type=float, default=1.0,
                    help="seconds between API calls (default 1.0)")
    ap.add_argument("--max-games", type=int, default=0,
                    help="cap box-score phase to N games (for testing; 0 = all)")
    ap.add_argument("--force-schedule", action="store_true",
                    help="re-fetch schedule even if file exists")
    ap.add_argument("--skip-boxes", action="store_true",
                    help="skip phase 4 (box scores) — do just schedule+stats+rosters")
    ap.add_argument("--only-boxes", action="store_true",
                    help="skip phases 1-3, only do box scores (requires schedule on disk)")
    args = ap.parse_args()
    global SEASON, RAW_DIR
    SEASON = args.season
    RAW_DIR = Path("data/raw") / SEASON

    print(f"\n[backfill-{SEASON}] starting  sleep={args.sleep}s  max_games={args.max_games or 'all'}\n")
    t0 = time.time()

    if args.only_boxes:
        sched_path = APP_PUBLIC / f"league_schedule-{SEASON}.json"
        if not sched_path.exists():
            print(f"ERROR: --only-boxes requires {sched_path} to exist")
            sys.exit(1)
        schedule = json.loads(sched_path.read_text())
        seen = set()
        played = []
        for tid_s, tinfo in schedule.get("schedules_by_team", {}).items():
            for g in tinfo.get("games", []):
                gid = g.get("game_id")
                if gid and g.get("status_code") == 3 and gid not in seen and gid[:3] == "002":
                    seen.add(gid)
                    played.append((gid, g.get("date", "")))
        played.sort()
    else:
        played = phase_schedule(args)
        phase_team_stats(args)
        phase_rosters(args)

    phase_boxes(args, played)

    elapsed = (time.time() - t0) / 60
    print(f"\n[backfill-{SEASON}] all phases complete. total elapsed {elapsed:.1f} min")
    print(f"\nNext steps (run in this order):")
    print(f"  python3 -m pipeline.transform_team_rosters --season {SEASON}")
    print(f"  python3 -m pipeline.transform_team_game_logs --season {SEASON}")
    print(f"  python3 -m pipeline.build_player_games --seasons {SEASON}")
    print(f"  python3 -m pipeline.build_stints --season {SEASON}")
    print(f"  python3 -m pipeline.build_multiyear_spm --seasons {SEASON} 2025-26 2026-27")
    print(f"  python3 -m scripts.validate_him_v2_vs_epm --paste ~/Projects/hawkstracker/data/third-party/dt_epm_combined.txt")


if __name__ == "__main__":
    main()
