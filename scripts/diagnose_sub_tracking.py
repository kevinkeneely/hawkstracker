"""Diagnose on/off attribution bug — which subs fail and why."""
import json
from pipeline.pbp_events import parse_sub, _norm, get_starters
from scripts.build_on_off_rim_share import _build_name_to_pid_robust as build_name_to_pid
from pipeline import league_box_cache

season, gid = "2026-27", "0022600114"
pbp = json.loads(open(f"data/raw/league_pbp/{season}/{gid}.json").read())
box = league_box_cache.load(gid)
rosters = json.loads(open(f"app/public/team_rosters-{season}.json").read())

starters = get_starters(box)
on_floor = {int(tid): set(pids) for tid, pids in starters.items()}
team_ids = sorted(on_floor.keys())
tid_to_name = {tid: build_name_to_pid(rosters["teams"][str(tid)]["players"]) for tid in team_ids}
pid_to_name = {}
for tid in team_ids:
    for p in rosters["teams"][str(tid)]["players"]:
        pid_to_name[p["player_id"]] = p["name"]

actions = pbp["game"]["actions"]

sub_total = sub_resolved = sub_unresolved = sub_outgoing_not_on_floor = 0
period_boundary_floor = {}
sizes_wrong = []
last_period = 0

for a in actions:
    atype = a.get("actionType", "")
    tid = a.get("teamId", 0) or 0
    period = a.get("period", 0)

    if period != last_period and period > 0:
        period_boundary_floor[period] = {tid: len(on_floor.get(tid, set())) for tid in team_ids}
        last_period = period

    if atype == "Substitution":
        sub_total += 1
        desc = a.get("description", "")
        incoming_name, _ = parse_sub(desc)
        outgoing_pid = a.get("personId", 0) or 0
        lookup = tid_to_name.get(tid, {})
        incoming_pid = lookup.get(_norm(incoming_name)) if incoming_name else None
        team_floor = on_floor.setdefault(tid, set())
        was_on_floor = outgoing_pid in team_floor
        if not was_on_floor: sub_outgoing_not_on_floor += 1
        if incoming_pid: sub_resolved += 1
        else:
            sub_unresolved += 1
            if sub_unresolved <= 10:
                print(f"  UNRESOLVED: desc={desc!r} incoming_name={incoming_name!r} tid={tid}")
        if was_on_floor: team_floor.discard(outgoing_pid)
        if incoming_pid: team_floor.add(incoming_pid)
        if len(team_floor) != 5:
            sizes_wrong.append((period, tid, len(team_floor), desc, a.get("personId")))

print(f"\n=== SUMMARY ===")
print(f"Total sub events:        {sub_total}")
print(f"  resolved:              {sub_resolved}")
print(f"  unresolved:            {sub_unresolved}")
print(f"  outgoing-not-on-floor: {sub_outgoing_not_on_floor}")
print(f"\nFloor size at start of each period:")
for p in sorted(period_boundary_floor):
    sizes = period_boundary_floor[p]
    print(f"  P{p}: {sizes}")
print(f"\nFloor-size-not-5 instances: {len(sizes_wrong)}")
if sizes_wrong:
    print("First 10:")
    for p, tid, sz, desc, pid in sizes_wrong[:10]:
        pname = pid_to_name.get(pid, f"pid_{pid}")
        print(f"  P{p} tid={tid} size={sz} outgoing={pname!r} desc={desc!r}")
