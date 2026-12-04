"""
A save's ancestors (parent links) with camera position, label and route length: where along the chain the camera y
left the corridor's usual value. Also lists the first saves (lowest rows) found at a given corridor camera y.
Usage: python checks/merge/ancestry.py <run> <camera y> [how many first saves, default 3]
"""
import sys

from checks.merge.common import emulator, in_corridor, label, load, state

if __name__ == "__main__":
    run, y = sys.argv[1], int(sys.argv[2])
    count = int(sys.argv[3]) if len(sys.argv) > 3 else 3
    data, live = load(run)
    positions, parents, paths = data["positions"], data["parents"], data["paths"]
    has = data["states"].live
    emu = emulator()
    found = []
    for i in live:
        if positions[i] is not None and positions[i][1] == y and in_corridor(label(emu.memory(state(data, i)))):
            found.append(i)
            if len(found) == count:
                break
    for i in found:
        print(f"save {i} at camera {positions[i]}; ancestors:")
        j = i
        while j >= 0:
            lab = label(emu.memory(state(data, j))) if has(j) else ("retired",)
            print(f"  {j:6} camera {positions[j]}  {lab}  place {data['places'][j][:5]}")
            j = parents[j]
