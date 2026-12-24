"""One-shot inspection: fetch PBP v3 for ATL vs OKC (Dec 20, 2026) and
report which event types exist. Critical check: do substitution events
exist, and how are the incoming / outgoing players tagged?

Supports Phase 1 of claude/pbp-pipeline-plan.md — V3 field inventory
before we commit to building the fetcher on top of this endpoint.
"""
from nba_api.stats.endpoints import playbyplayv3
import json

resp = playbyplayv3.PlayByPlayV3(game_id="0022600405")
data = json.loads(resp.get_json())
actions = data["game"]["actions"]
print(f"Total events: {len(actions)}")

# Unique actionType values
types = {}
for a in actions:
    types.setdefault(a["actionType"], 0)
    types[a["actionType"]] += 1
print("\nEvent type counts:")
for t, n in sorted(types.items(), key=lambda x: -x[1]):
    print(f"  {n:4d}  {t}")

# Show first example of each "critical" event
for target in ["Substitution", "substitution", "Rebound", "Turnover", "Timeout", "Steal", "Block"]:
    matches = [a for a in actions if a["actionType"].lower() == target.lower()]
    if matches:
        print(f"\n--- Sample {target} event ---")
        print(json.dumps(matches[0], indent=2))

# Steals/blocks may be attached to Made/Missed Shot events rather than
# standalone. Sample a missed shot to see if blocker is tagged.
missed = [a for a in actions if a["actionType"] == "Missed Shot"]
if missed:
    print("\n--- Sample Missed Shot (checking for blocker tagging) ---")
    print(json.dumps(missed[0], indent=2))
