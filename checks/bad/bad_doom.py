"""
Is "doomed when standing still" doomed under play? For sampled live saves: still-twin class (fine / doomed / deaf,
as bad_deaf), then 6 random sticky tries of 50 steps (keep 0.9): share that end deaf (dead/game over). Also how
doom splits by missiles and energy (grading labels only, for measuring).
Usage: python -m checks.bad_doom <run> [saves]
"""
import collections, sys
import numpy as np
import checkpoints
from controls import ACTIONS, FRAMES_PER_STEP, pickable
from checks.bad_common import emulator, STILL
from checks.bad_deaf import deaf, later
import metroid

TRIES, STEPS, KEEP = 6, 50, 0.9


def random_try(emu, state, rng):
    emu.load(state)
    a = int(rng.integers(pickable(ACTIONS)))
    for _ in range(STEPS):
        if rng.random() > KEEP:
            a = int(rng.integers(pickable(ACTIONS)))
        emu.run(ACTIONS[a], FRAMES_PER_STEP)
    return emu.save()


if __name__ == "__main__":
    run = sys.argv[1]
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 400
    saves = checkpoints.open_saves(run)
    live = saves.live()
    emu = emulator()
    rng = np.random.default_rng(1)
    died = collections.defaultdict(list)
    supplies = collections.defaultdict(list)
    for i in rng.choice(live, min(count, len(live)), replace=False):
        s = saves.state(i)
        if deaf(emu, s):
            continue
        kind = "doomed" if deaf(emu, later(emu, s)[0]) else "fine"
        died[kind].append(np.mean([deaf(emu, random_try(emu, s, rng)) for _ in range(TRIES)]))
        m = emu.memory(s)
        supplies[kind].append((int(m[metroid.at(metroid.CURRENT_MISSILES)]), metroid.energy_of(m)))
    for k, v in died.items():
        v = np.array(v)
        sup = np.array(supplies[k])
        print(f"  {k}: {len(v)} saves; random tries that end dead/deaf: mean {v.mean():.0%}, saves where all {TRIES} do {np.mean(v == 1):.0%}, none {np.mean(v == 0):.0%}; "
              f"median energy {np.median(sup[:, 1])}, holding 5+ missiles {np.mean(sup[:, 0] >= 5):.0%}")
