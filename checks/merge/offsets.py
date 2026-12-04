"""
How far each live save's stored dead-reckoned camera is from its replayed truth (truth.py): the offset a merge would have
to undo. Offsets shared by many saves are whole copies; the split by axis says which loss made them.
Usage: python checks/merge/offsets.py <run>
"""
import json
import sys
from collections import Counter
from pathlib import Path

from checks.merge.common import emulator, label, load, state

if __name__ == "__main__":
    run = sys.argv[1]
    data, live = load(run)
    positions = data["positions"]
    true_at = {int(k): tuple(v) for k, v in json.loads((Path("runs/merge") / (run.replace("/", "_") + ".truth.json")).read_text()).items()}
    emu = emulator()
    offsets, kinds = Counter(), Counter()
    for i in live:
        if positions[i] is None or i not in true_at:
            continue
        lab = label(emu.memory(state(data, i)))
        if lab[0] == "mode":
            kinds["not playing"] += 1
            continue
        dx, dy = (p - t for p, t in zip(positions[i], true_at[i]))
        offsets[dx, dy] += 1
        kinds["exact" if (dx, dy) == (0, 0) else "x only" if not dy else "y only" if not dx else "both"] += 1
    total = sum(offsets.values())
    print(f"{run}: {total} playing saves; offset kinds {dict(kinds)}")
    print("commonest offsets (dead-reckoned minus true camera):", offsets.most_common(15))
    print(f"distinct offsets {len(offsets)}; saves on offsets held by >= 100 saves: "
          f"{sum(n for n in offsets.values() if n >= 100) / total:.1%}")
