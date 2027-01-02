"""
Fetch lineups + on/off splits for all 30 NBA teams.

Phase 2 (Dec 3 PM): the league-wide pivot's Lineups-tab piece. The existing
pipeline/transform_lineups.py and transform_onoff.py are Hawks-only; this
script is their 30-team equivalent. See post-launch-followups #36 context.

Writes per-team:
  app/public/lineups/<SEASON>/<TEAM_ID>/latest-5man.json
  app/public/lineups/<SEASON>/<TEAM_ID>/latest-4man.json
  app/public/lineups/<SEASON>/<TEAM_ID>/latest-3man.json
  app/public/lineups/<SEASON>/<TEAM_ID>/latest-2man.json
  app/public/lineups/<SEASON>/<TEAM_ID>/latest-onoff.json

File shapes mirror the Hawks-only scripts exactly so LineupsPage's
existing readers (OnOffView + GroupManView) need no change beyond
swapping the data source to the per-team path.

API cost: 30 teams * (4 group sizes * 2 measure types + 1 on/off) = 270
calls. At 1.0s RATE_LIMIT_SLEEP that's ~4.5 min added to the daily cron.
Why Option B (per-team fetches) over Option A (league-wide one call per
group size): Kevin picked (b) to be safe against on/off aggregation
edge cases where league-wide-no-team-filter might return different
numbers than per-team-with-filter. If daily cost ever hurts, flip to (a).

ATL is included in the loop; the old Hawks-only transform_lineups +
transform_onoff still run alongside this script (left in daily-refresh
as a backward-compat safety net; the old Hawks-only
/lineups/<SEASON>/latest-*.json paths become orphaned when the frontend
switches to the per-team paths in the Phase 2 Lineups-tab frontend swap).
"""

import argparse
import json
import time
from datetime import datetime, date, timezone
from pathlib import Path

from nba_api.stats.endpoints import teamdashlineups, teamplayeronoffsummary

from pipeline.config import SEASON
from pipeline.fetch import TIMEOUT, fetch_with_retries, RATE_LIMIT_SLEEP

OUT_BASE = Path("app/public/lineups") / SEASON
TEAM_ROSTERS_PATH = Path("app/public") / f"team_rosters-{SEASON}.json"

GROUP_SIZES = [5, 4, 3, 2]


def _load_team_ids(season: str = SEASON):
    """Return list of (team_id, tricode, name) for all 30 teams.

    Reads from team_rosters-<season>.json (built by transform_team_rosters);
    keyed by team_id string with {tricode, name, players} values.
    """
    rosters_path = Path("app/public") / f"team_rosters-{season}.json"
    if not rosters_path.exists():
        raise FileNotFoundError(
            f"{rosters_path} not found - run transform_team_rosters first"
        )
    d = json.load(open(rosters_path))
    out = []
    for team_id_str, team in d.get("teams", {}).items():
        tid = int(team_id_str)
        # Skip the NBA Europe exhibition team (tricode LON, team_id 50015)
        # which appears in some league files but isn't a real NBA team.
        if tid == 50015:
            continue
        out.append((tid, team.get("tricode"), team.get("name")))
    return sorted(out, key=lambda t: t[1])  # sort by tricode for stable log output


def _parse_player_ids(group_id: str):
    """NBA.com GROUP_ID is dash-joined like "-203468-1629638-" — return list of ints."""
    return [int(x) for x in group_id.strip("-").split("-") if x]


def fetch_team_lineups(team_id: int, group_quantity: int, season: str = SEASON) -> list[dict]:
    """Advanced measure for one team + one group size. Returns clean dicts.
    Mirrors transform_lineups.fetch_lineups() shape exactly."""
    endpoint = fetch_with_retries(
        teamdashlineups.TeamDashLineups,
        team_id=team_id,
        season=season,
        measure_type_detailed_defense="Advanced",
        group_quantity=group_quantity,
        timeout=TIMEOUT,
    )
    payload = json.loads(endpoint.get_json())
    lineups_rs = next(rs for rs in payload["resultSets"] if rs["name"] == "Lineups")
    h = lineups_rs["headers"]
    i = {name: h.index(name) for name in h}
    out = []
    for row in lineups_rs["rowSet"]:
        out.append({
            "group_id":    row[i["GROUP_ID"]],
            "group_name":  row[i["GROUP_NAME"]],
            "player_ids":  _parse_player_ids(row[i["GROUP_ID"]]),
            "gp":          row[i["GP"]],
            "w":           row[i["W"]],
            "l":           row[i["L"]],
            "min":         row[i["MIN"]],
            "off_rating":  row[i["OFF_RATING"]],
            "def_rating":  row[i["DEF_RATING"]],
            "net_rating":  row[i["NET_RATING"]],
            "ts_pct":      row[i["TS_PCT"]],
            "efg_pct":     row[i["EFG_PCT"]],
            "oreb_pct":    row[i["OREB_PCT"]],
            "dreb_pct":    row[i["DREB_PCT"]],
            "reb_pct":     row[i["REB_PCT"]],
            "tm_tov_pct":  row[i["TM_TOV_PCT"]],
            "pace":        row[i["PACE"]],
            "ast_pct":     row[i["AST_PCT"]],
            "poss":        row[i["POSS"]],
        })
    return out


def enrich_team_with_base_stats(team_id: int, lineups: list[dict], group_quantity: int, season: str = SEASON) -> None:
    """Merge Base-measure FG/3P/FT splits keyed by GROUP_ID. Mutates in place.
    Mirrors transform_lineups.enrich_with_base_stats()."""
    endpoint = fetch_with_retries(
        teamdashlineups.TeamDashLineups,
        team_id=team_id,
        season=season,
        measure_type_detailed_defense="Base",
        group_quantity=group_quantity,
        timeout=TIMEOUT,
    )
    payload = json.loads(endpoint.get_json())
    base_rs = next(rs for rs in payload["resultSets"] if rs["name"] == "Lineups")
    h = base_rs["headers"]
    i = {name: h.index(name) for name in h}
    base_by_gid = {
        row[i["GROUP_ID"]]: {
            "fg_pct":  row[i["FG_PCT"]],
            "fg3_pct": row[i["FG3_PCT"]],
            "ft_pct":  row[i["FT_PCT"]],
            "pts":     row[i["PTS"]],
            "fga":     row[i["FGA"]],
            "fg3a":    row[i["FG3A"]],
        }
        for row in base_rs["rowSet"]
    }
    for lineup in lineups:
        extras = base_by_gid.get(lineup["group_id"], {})
        lineup.update(extras)


def fetch_team_onoff(team_id: int, season: str = SEASON) -> list[dict]:
    """On/off splits for one team. Mirrors transform_onoff.fetch_onoff() shape."""
    endpoint = fetch_with_retries(
        teamplayeronoffsummary.TeamPlayerOnOffSummary,
        team_id=team_id,
        season=season,
        measure_type_detailed_defense="Advanced",
        timeout=TIMEOUT,
    )
    payload = json.loads(endpoint.get_json())
    on_rs = next(rs for rs in payload["resultSets"]
                 if rs["name"] == "PlayersOnCourtTeamPlayerOnOffSummary")
    off_rs = next(rs for rs in payload["resultSets"]
                  if rs["name"] == "PlayersOffCourtTeamPlayerOnOffSummary")

    def _row_to_dict(row, headers):
        return {h: row[idx] for idx, h in enumerate(headers)}

    on_by_pid = {r[on_rs["headers"].index("VS_PLAYER_ID")]: _row_to_dict(r, on_rs["headers"])
                 for r in on_rs["rowSet"]}
    off_by_pid = {r[off_rs["headers"].index("VS_PLAYER_ID")]: _row_to_dict(r, off_rs["headers"])
                  for r in off_rs["rowSet"]}

    players = []
    for pid, on in on_by_pid.items():
        off = off_by_pid.get(pid, {})
        net_on = on.get("NET_RATING")
        net_off = off.get("NET_RATING")
        swing = (net_on - net_off) if (net_on is not None and net_off is not None) else None
        players.append({
            "player_id":      pid,
            "player_name":    on.get("VS_PLAYER_NAME"),
            "gp_on":          on.get("GP"),
            "min_on":         on.get("MIN"),
            "off_rating_on":  on.get("OFF_RATING"),
            "def_rating_on":  on.get("DEF_RATING"),
            "net_rating_on":  net_on,
            "plus_minus_on":  on.get("PLUS_MINUS"),
            "gp_off":         off.get("GP"),
            "min_off":        off.get("MIN"),
            "off_rating_off": off.get("OFF_RATING"),
            "def_rating_off": off.get("DEF_RATING"),
            "net_rating_off": net_off,
            "plus_minus_off": off.get("PLUS_MINUS"),
            "net_swing":      swing,
        })
    return players


def write_team_lineups(team_id: int, group_quantity: int, lineups: list[dict], season: str = SEASON):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    team_dir = Path("app/public/lineups") / season / str(team_id)
    team_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "season":       season,
        "generated_at": now,
        "group_size":   group_quantity,
        "min_min":      0,
        "team_id":      team_id,
        "lineups":      lineups,
    }
    (team_dir / f"latest-{group_quantity}man.json").write_text(json.dumps(payload))


def write_team_onoff(team_id: int, players: list[dict], season: str = SEASON):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    team_dir = Path("app/public/lineups") / season / str(team_id)
    team_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "season":       season,
        "generated_at": now,
        "team_id":      team_id,
        "players":      players,
    }
    (team_dir / "latest-onoff.json").write_text(json.dumps(payload))


def run(season: str = SEASON):
    teams = _load_team_ids(season=season)
    print(f"[league_lineups] season={season}, {len(teams)} teams, ~270 API calls total")
    start = time.time()

    # Dec 4 fix (3:40 AM): wrap each team's fetches in try/except.
    # Tonight's cron crashed when NBA.com returned non-JSON (likely an
    # HTML throttle page) on team 8's on/off call — killed the whole run.
    # Now a single team's failure is logged and skipped so the other 29
    # teams' data still refreshes.
    failed = []
    for team_idx, (team_id, tricode, name) in enumerate(teams, 1):
        print(f"  [{team_idx:2d}/{len(teams)}] {tricode} ({name})")
        try:
            # Group sizes 5/4/3/2 — each needs Advanced + Base calls
            for gq in GROUP_SIZES:
                lineups = fetch_team_lineups(team_id, gq, season=season)
                time.sleep(RATE_LIMIT_SLEEP)
                enrich_team_with_base_stats(team_id, lineups, gq, season=season)
                time.sleep(RATE_LIMIT_SLEEP)
                write_team_lineups(team_id, gq, lineups, season=season)

            # On/off for this team
            players = fetch_team_onoff(team_id, season=season)
            time.sleep(RATE_LIMIT_SLEEP)
            write_team_onoff(team_id, players, season=season)
        except Exception as e:
            print(f"    FAILED {tricode}: {type(e).__name__}: {e}")
            failed.append(tricode)

    elapsed = time.time() - start
    if failed:
        print(f"[league_lineups] done in {elapsed:.1f}s with {len(failed)} team failures: {', '.join(failed)}")
    else:
        print(f"[league_lineups] done, {elapsed:.1f}s elapsed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch league-wide lineups + on/off for a season.")
    parser.add_argument(
        "--season",
        default=SEASON,
        metavar="YYYY-YY",
        help=f"Season to fetch (default: {SEASON} from pipeline.config).",
    )
    args = parser.parse_args()
    run(season=args.season)
