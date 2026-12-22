"""
A Metroid run's score from its facts (grading only): the frames it played, the frames it took to leave the start (the
first time it stood in more than START_ROOMS map rooms; None: not by the frames played), and at each frame budget the
metroid.progress nodes done, the map rooms reached and the saves (and places) live then. rooms_read: which kind of room the
run's labels hold (metroid.progress): counts of rooms compare only between runs of one kind.

    tools/dev python -m metroid.score <facts.sqlite> <budget frames>...

prints one line of key=value (key@budget for each budget), for tools/lanes' results.
"""
import importlib
import json
import sys

import facts

progress = importlib.import_module("metroid.progress")  # metroid/__init__ exports a function of that name

START_ROOMS = 9  # the power-on start screens every run reaches first (reports/item-trap/PLAN.md: checked on 9 runs)


def escape_frames(evidence):
    firsts = sorted(evidence.cells.values())
    return firsts[START_ROOMS] if len(firsts) > START_ROOMS else None


def score(connection, budgets):
    run = connection.execute("SELECT MIN(id) FROM runs").fetchone()[0]
    graph = json.loads(progress.GRAPH.read_text())
    evidence = progress.evidence_of(connection, run, graph)
    fields = {"played": facts.frames_so_far(connection, run), "escape": escape_frames(evidence), "rooms_read": evidence.rooms_read()}
    for budget in budgets:
        done = [n["id"] for n in graph["nodes"] if (found := progress.done_frames(n, graph, evidence)) and found[0] <= budget]
        live, places = facts.live_at(connection, run, budget)
        fields |= {f"nodes@{budget}": len(done), f"rooms@{budget}": sum(f <= budget for f in evidence.cells.values()),
                   f"live@{budget}": live, f"places@{budget}": places, f"done@{budget}": ",".join(done) or "-"}
    return fields


if __name__ == "__main__":
    connection = facts.reader(sys.argv[1])
    print(" ".join(f"{k}={v}" for k, v in score(connection, [int(b) for b in sys.argv[2:]]).items()))
