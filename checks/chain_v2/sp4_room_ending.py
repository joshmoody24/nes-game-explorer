"""Usage (from a checkout whose runs/ holds sp4: the unit's ~/code/explorer-reddoor): python -m checks.chain_v2.sp4_room_ending
Which of sp4's steps would have ended which direction under heads.quiet_streaks counting chain-new rooms (chain.rooms)
instead of places, with sp4's own heads (a direction that ends would have changed the later heads; not simulated).
Reads the facts read-only."""
import json
import sqlite3
from pathlib import Path

import chain
import heads

c = sqlite3.connect("file:runs/explorer.sqlite?mode=ro", uri=True, timeout=600)
seen_places, seen_rooms, streaks = set(), set(), {}
for record in map(json.loads, open(Path("runs/autochain/sp4.jsonl"))):
    k = record["step"]
    experiment = c.execute("SELECT id FROM experiments WHERE question LIKE ? ORDER BY id DESC LIMIT 1", (f"autochain split sp4 step {k}:%",)).fetchone()[0]
    forks = {}
    for run, name in c.execute("SELECT id, name FROM runs WHERE experiment = ? AND outcome IS NOT NULL", (experiment,)):
        forks.setdefault(name.split("/")[1], []).append(run)
    places = {bench: {p for run in runs for (p,) in c.execute("SELECT DISTINCT place FROM saves WHERE run = ?", (run,))} for bench, runs in forks.items()}
    new_rooms = {bench: chain.rooms(p) - seen_rooms for bench, p in places.items()}
    by_direction = {d: len(new_rooms[bench]) for d, bench in record["heads before"].items() if d in heads.DIRECTIONS}
    streaks, ended = heads.quiet_streaks(by_direction, streaks, 2)
    print(json.dumps({"step": k, "chain-new places": {b: len(p - seen_places) for b, p in places.items()},
                      "chain-new rooms per direction": by_direction, "would end": ended}), flush=True)
    seen_places |= set().union(*places.values())
    seen_rooms |= chain.rooms(seen_places)
