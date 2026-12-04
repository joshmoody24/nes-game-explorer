"""Records follow bytes: are they bytes that change on their own (clutter), because of me, or neither?"""
import collections, os, sys
import numpy as np
import checkpoints
from controls import ACTIONS, FRAMES_PER_STEP
from emulator import Emulator
from explorers import ROM
from places import is_record

STEPS = 40


def twins(emulator, state, action):
    ends = []
    for plan in ([0] * STEPS, [action] * 3 + [0] * (STEPS - 3)):
        emulator.load(state)
        for a in plan:
            emulator.run(ACTIONS[a], FRAMES_PER_STEP)
        ends.append(emulator.memory().astype(np.int16))
    return ends


def main():
    saves = checkpoints.open_saves(sys.argv[1])
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    live = set(saves.live())
    records = [i for i, p in enumerate(saves.places) if p is not None and is_record(p) and i in live]
    tried = collections.Counter()
    by_byte = collections.defaultdict(list)
    for i in records:
        tried[saves.places[i][2]] += saves.times_chosen[i]
        by_byte[saves.places[i][2]].append(i)
    total = sum(tried.values())
    all_tries = sum(saves.times_chosen[i] for i in live)
    print(f"{len(records)} record saves of {len(live)}; tries from records {total} of {all_tries} ({total / all_tries:.0%}); {len(by_byte)} bytes")
    rng = np.random.default_rng(0)
    kinds = collections.Counter()
    rows = []
    for b, _ in tried.most_common(25):
        own = mine = 0
        sample = rng.choice(by_byte[b], min(6, len(by_byte[b])), replace=False)
        for i in sample:
            state = saves.state(i)
            start = emulator.memory(state).astype(np.int16)
            for action in (5, 10, 1, 2):
                still, nudged = twins(emulator, state, action)
                own += still[b] != start[b] and still[b] == nudged[b]
                mine += still[b] != nudged[b]
        n = 4 * len(sample)
        kind = "on its own" if own > n / 2 else "because of me" if mine > n / 4 else "neither"
        kinds[kind] += tried[b]
        rows.append(f"  byte {b} ({hex(b)}): {tried[b]} tries ({tried[b] / total:.0%}); changed on its own {own}/{n}, because of a nudge {mine}/{n} -> {kind}")
    print("\n".join(rows))
    print("tries from records by kind (top 25 bytes):", {k: f"{v / total:.0%}" for k, v in kinds.items()})


if __name__ == "__main__":
    main()
