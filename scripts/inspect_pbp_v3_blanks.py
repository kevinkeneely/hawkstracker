"""Characterize the 29 blank-actionType events in V3's PBP output.
Needed before Phase 2 lineup reconstruction, since any blank-event
sub-adjacency could trip up the state machine."""
from nba_api.stats.endpoints import playbyplayv3
import json

resp = playbyplayv3.PlayByPlayV3(game_id="0022600405")
actions = json.loads(resp.get_json())["game"]["actions"]

blanks = [a for a in actions if a["actionType"] == ""]
print(f"Blank-actionType events: {len(blanks)}\n")

# Show each one with the fields that usually carry meaning
for b in blanks:
    print(f"#{b['actionNumber']:3d} p{b['period']} {b['clock']} "
          f"team={b.get('teamTricode','?'):3s} "
          f"person={b.get('playerName') or '—':20s} "
          f"subType={b.get('subType','')!r:20s} "
          f"desc={b.get('description','')!r}")
