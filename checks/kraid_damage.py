"""
How much of Kraid's HP each weapon takes (grading bytes, a seconds-long probe): from a saved state in his room, random
tries (held buttons, as the explorer presses them), with the items byte ($6878) as saved, without the Long Beam, and
with the Ice Beam. Each drop of the real Kraid's HP (metroid.kraid_hp) counts as a missile hit when a missile left
within the last MISSILE_STEPS steps and none has been counted for it, else as a beam hit.

Usage: python -m checks.kraid_damage <state file> [tries per variant]
"""
import os
import sys
from collections import Counter
from multiprocessing import Pool

import numpy as np

STEPS, MISSILE_STEPS = 200, 40
LONG_BEAM, ICE_BEAM = 0x04, 0x80
VARIANTS = {"as saved": lambda v: v, "no Long Beam": lambda v: v & ~LONG_BEAM, "Ice Beam": lambda v: v | ICE_BEAM}


def tries(job):
    from controls import FRAMES_PER_STEP, actions
    from emulator import Emulator
    from explorers import ROM
    from metroid import ITEMS, at, kraid_slot
    state, variant, seeds = job
    e = Emulator(os.environ["QUICKNES_CORE"], ROM)
    offset = e.state_offsets(np.array([at(ITEMS)]))[0]
    poked = bytearray(state)
    poked[offset] = VARIANTS[variant](poked[offset])
    buttons = actions(True)
    hits, lowest = Counter(), 96
    for seed in seeds:
        rng = np.random.default_rng(seed)
        e.load(bytes(poked))
        m = e.memory()
        slot, missiles, fired = kraid_slot(m), int(m[4217]), []
        hp = slot[1] if slot else None
        action = rng.integers(len(buttons))
        for step in range(STEPS):
            if rng.random() > 0.9:
                action = rng.integers(len(buttons))
            e.run(buttons[action], FRAMES_PER_STEP)
            m = e.memory()
            now_slot, left = kraid_slot(m), int(m[4217])
            now = now_slot[1] if now_slot and slot and now_slot[0] == slot[0] else None  # the same slot between steps
            if left < missiles:
                fired += [step] * (missiles - left)  # gross: refills don't hide shots
            missiles = left
            slot = now_slot or slot
            if hp is not None and now is not None and now < hp:
                recent = [s for s in fired if step - s <= MISSILE_STEPS]
                if recent:
                    fired.remove(recent[0])
                    hits[("missile", hp - now)] += 1
                else:
                    hits[("beam", hp - now)] += 1
                lowest = min(lowest, now)
            hp = now if now is not None else hp
    return hits, lowest


if __name__ == "__main__":
    state = open(sys.argv[1], "rb").read()
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 400
    with Pool(12) as pool:
        for name in VARIANTS:
            out = pool.map(tries, [(state, name, range(k, n, 12)) for k in range(12)])
            hits = sum((h for h, _ in out), Counter())
            print(f"{name}: {n} tries x {STEPS} steps; HP drops (weapon, amount): {sorted(hits.items())}; lowest HP {min(l for _, l in out)}", flush=True)
