"""
Transform the raw ScheduleLeagueV2 dump into a per-team schedule file.

Reads: data/raw/<SEASON>/schedule_upcoming_<date>.json  (fetched by
       pipeline.fetch_upcoming — the full NBA season schedule, all 30 teams).

Writes: app/public/league_schedule-<SEASON>.json  with shape:
    {
        "season": "2026-27",
        "generated_at": "2026-12-01T16:30:00Z",
        "schedules_by_team": {
            "1610612737": {        # team_id as string key (JSON safe)
                "team_tricode": "ATL",
                "team_name": "Atlanta Hawks",
                "games": [
                    {
                        "game_id":   "0022600321",
                        "date":      "2026-12-01",
                        "opp_tricode": "MIA",
                        "opp_name":  "Miami Heat",
                        "home_away": "away",
                        "status":    "7:30 pm ET",
                        "status_code": 1,     # 1=scheduled, 2=live, 3=Final
                        "team_score": 0,
                        "opp_score":  0,
                        "broadcasts": ["TNT"]  # national TV only; [] if local-only (added Dec 14, 2026)
                    },
                    ...
                ]
            },
            ...
        }
    }

Per-game shape matches pipeline.transform_schedule output (schedule-<SEASON>.json)
one-for-one so the frontend can share logic. Only difference: 'hawks_score' →
'team_score' since this file isn't Hawks-centric.

Added Dec 1, 2026 as part of the matchup-preview-all-teams feature. See
`claude/matchup-preview-all-teams-plan.md` — frontend MatchupPreview component
reads this file to show a next-game card on every /teams/:tricode page.

Downstream consumer: app/src/components/MatchupPreview.jsx
"""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from pipeline.config import SEASON

RAW_DIR = Path("data/raw") / SEASON
OUT_PATH = Path("app/public") / f"league_schedule-{SEASON}.json"


def latest_upcoming_file(season: str = SEASON) -> Path | None:
    """Pick the most recent schedule_upcoming_*.json raw dump."""
    raw_dir = Path("data/raw") / season
    files = sorted(raw_dir.glob("schedule_upcoming_*.json"))
    return files[-1] if files else None


def format_status(game: dict) -> tuple[str, int]:
    """
    Normalize NBA's gameStatus (int) + gameStatusText (str) into our
    (status, status_code) pair.

    status_code mirrors schedule-<SEASON>.json: 1=scheduled, 2=live, 3=Final.
    status is a short human-readable string ("7:30 pm ET", "Final", "Q3 4:12").
    """
    code = game.get("gameStatus", 1)
    text = (game.get("gameStatusText") or "").strip()
    # NBA's statusText for upcoming games is like " 7:30 pm ET" (leading space)
    return text or ("TBD" if code == 1 else "Final"), code


def extract_national_tv(game: dict) -> list[str]:
    """Return a list of national TV broadcaster abbreviations for a game,
    e.g. ["TNT"], ["ESPN"], ["NBA TV"], or [] when nothing national is set.

    Local RSN broadcasters (home/away TV), radio, and OTT are intentionally
    dropped — the Tonight's Games card wants the "what channel is this on
    nationally?" answer, which a casual fan cares about. Local RSN varies
    by market and would clutter the strip.

    Added Dec 14, 2026. See `claude/handoff-dec14-session4-widgets.md`
    and the Tonight's Games v1 plan doc entry on broadcasters.
    """
    broadcasters = (game.get("broadcasters") or {})
    national = broadcasters.get("nationalBroadcasters") or []
    out = []
    for b in national:
        if (b.get("broadcasterMedia") or "").lower() != "tv":
            continue
        abbrev = (b.get("broadcasterAbbreviation") or "").strip()
        if abbrev and abbrev not in out:
            out.append(abbrev)
    return out


def run(season: str = SEASON):
    raw_dir = Path("data/raw") / season
    out_path = Path("app/public") / f"league_schedule-{season}.json"
    raw_path = latest_upcoming_file(season=season)
    if raw_path is None:
        print(f"[league_schedule] no raw upcoming schedule at {raw_dir}; nothing to do")
        return

    data = json.loads(raw_path.read_text())
    game_dates = data.get("leagueSchedule", {}).get("gameDates", [])

    # Walk every game and append two entries (one per team) into their own lists.
    # We key by team_id (int) → convert to str on write so JSON keys are stable.
    schedules: dict[int, dict] = {}

    for date_bucket in game_dates:
        for g in date_bucket.get("games", []):
            home = g.get("homeTeam") or {}
            away = g.get("awayTeam") or {}
            home_id = home.get("teamId")
            away_id = away.get("teamId")
            if not home_id or not away_id:
                continue

            # NBA returns gameDateEst as 'YYYY-MM-DDTHH:MM:SSZ'. We want the
            # date part only (matches schedule-<SEASON>.json shape).
            date_iso = (g.get("gameDateEst") or "")[:10]
            status, status_code = format_status(g)
            game_id = g.get("gameId") or ""
            home_score = home.get("score") or 0
            away_score = away.get("score") or 0
            broadcasts = extract_national_tv(g)  # e.g. ["TNT"]; [] if local-only

            # Home team's entry: opp is the away team
            schedules.setdefault(home_id, {
                "team_tricode": home.get("teamTricode"),
                "team_name":    f"{home.get('teamCity', '')} {home.get('teamName', '')}".strip(),
                "games": [],
            })["games"].append({
                "game_id":    game_id,
                "date":       date_iso,
                "opp_tricode": away.get("teamTricode"),
                "opp_name":   f"{away.get('teamCity', '')} {away.get('teamName', '')}".strip(),
                "home_away":  "home",
                "status":     status,
                "status_code": status_code,
                "team_score": home_score,
                "opp_score":  away_score,
                "broadcasts": broadcasts,
            })

            # Away team's entry: opp is the home team
            schedules.setdefault(away_id, {
                "team_tricode": away.get("teamTricode"),
                "team_name":    f"{away.get('teamCity', '')} {away.get('teamName', '')}".strip(),
                "games": [],
            })["games"].append({
                "game_id":    game_id,
                "date":       date_iso,
                "opp_tricode": home.get("teamTricode"),
                "opp_name":   f"{home.get('teamCity', '')} {home.get('teamName', '')}".strip(),
                "home_away":  "away",
                "status":     status,
                "status_code": status_code,
                "team_score": away_score,
                "opp_score":  home_score,
                "broadcasts": broadcasts,
            })

    # Sort each team's games by date so "next game" = first non-Final entry
    # (matches the MatchupPreview Hawks-only logic).
    for team_entry in schedules.values():
        team_entry["games"].sort(key=lambda x: (x["date"], x["game_id"]))

    # Serialize with string keys (JSON requires string keys anyway).
    out = {
        "season": season,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "schedules_by_team": {str(k): v for k, v in sorted(schedules.items())},
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out))
    team_count = len(schedules)
    game_total = sum(len(v["games"]) for v in schedules.values())
    print(f"[league_schedule] wrote {out_path} ({team_count} teams, {game_total} team-game rows)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build app/public/league_schedule-<SEASON>.json for a season.")
    parser.add_argument("--season", default=SEASON, metavar="YYYY-YY",
                        help=f"Season to transform (default: {SEASON} from pipeline.config).")
    args = parser.parse_args()
    run(season=args.season)
