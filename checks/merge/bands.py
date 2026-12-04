"""
Where a run's start-corridor saves sit by dead-reckoned camera y, and the parent -> child edges where a chain's camera y
jumped by a whole screen while both ends are in the corridor (or where a child first lands in a new copy).
Usage: python checks/merge/bands.py <run, e.g. chainprobe> [first row to call new, default 0]
"""
import sys
from collections import Counter

from checks.merge.common import emulator, in_corridor, label, load, state

if __name__ == "__main__":
    run = sys.argv[1]
    first_new = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    data, live = load(run)
    positions, parents = data["positions"], data["parents"]
    emu = emulator()
    labels = {i: label(emu.memory(state(data, i))) for i in live}
    corridor = [i for i in live if in_corridor(labels[i]) and positions[i] is not None]
    print(f"{run}: {len(live)} live saves, {len(corridor)} in the corridor")
    ys = Counter(positions[i][1] for i in corridor)
    print("corridor saves by camera y:", sorted(ys.items()))
    print("new rows only:", sorted(Counter(positions[i][1] for i in corridor if i >= first_new).items()))
    # Edges: child in the corridor at camera y Y; parent's camera y differs by a multiple of 240 (or parent not in corridor).
    edges = Counter()
    examples = {}
    for i in corridor:
        p = parents[i]
        if p < 0 or positions[p] is None:
            continue
        dy = positions[i][1] - positions[p][1]
        plab = labels[p] if p in labels else ("retired parent",)
        key = (positions[p][1], positions[i][1], plab if not in_corridor(plab) else "corridor")
        if dy:
            edges[key] += 1
            examples.setdefault(key, []).append((p, i))
    print("parent y -> child y (parent label) for corridor children whose camera y changed:")
    for key, n in edges.most_common(40):
        print(f"  {key}: {n}  e.g. {examples[key][:3]}")
