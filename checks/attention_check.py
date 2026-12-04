"""Where would tries go? For a snapshot, the chance the next try starts near the top of the climb (within 120 px of
the archive's highest save, by the autopsy's true heights), with each attention option off and on. No emulation."""
import json, os, sys
import numpy as np
from emulator import Emulator
from explorers import ROM, Settings
from go_explore import resumed_archive


def start_chances(archive):
    chance = np.zeros(len(archive.places))
    for _, share, members, within in archive.pools():
        chance[members] += share * within
    return chance


def main():
    name = sys.argv[1]
    heights = [json.loads(l) for l in open(f"runs/autopsy_shaft/bench_{name}.heights.jsonl")]
    top = max(h["settled"] for h in heights)
    near_top = {tuple(h["place"]) for h in heights if h["settled"] >= top - 120}
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    archive = resumed_archive([f"bench/{name}"], Settings(), emulator)
    rows = np.array([p is not None and tuple(p) in near_top for p in archive.places])
    line = [f"{name}: {rows.sum()} saves near the top ({top} px)"]
    for option in sys.argv[2:]:
        setattr(archive, option, False)
    for option in [None] + sys.argv[2:]:
        if option:
            setattr(archive, option, True)
        chance = start_chances(archive)
        line.append(f"{option or 'plain'} {chance[rows].sum():.2%}")
        if option:
            setattr(archive, option, False)
    print("; ".join(line), flush=True)


if __name__ == "__main__":
    main()
