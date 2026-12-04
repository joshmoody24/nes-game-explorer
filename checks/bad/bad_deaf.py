"""
Filter B: "input does nothing". A save is deaf when nudging left/right/jump/fire for 3 steps leaves memory the same
(<= 2 bytes off, e.g. a random generator mixing in input) as standing still, 20 steps later. "Doomed" (generic): not
deaf now, but deaf after standing still 60 steps (a death/game-over screen ahead). How many saves and tries are
deaf or doomed, how much do their tries yield, and what are they really (grading labels only)?
Usage: python -m checks.bad_deaf <run> [saves]
"""
import collections, sys
import numpy as np
import checkpoints
from controls import ACTIONS, FRAMES_PER_STEP
from checks.bad_common import emulator, STILL, FIRE, JUMP, LEFT, RIGHT
import metroid

AFTER, WAIT, SLACK = 20, 60, 2


def end(emu, state, plan):
    emu.load(state)
    for a in plan:
        emu.run(ACTIONS[a], FRAMES_PER_STEP)
    return emu.memory().astype(np.int16)


def deaf(emu, state):
    still = end(emu, state, [STILL] * AFTER)
    return all((end(emu, state, [a] * 3 + [STILL] * (AFTER - 3)) != still).sum() <= SLACK for a in (LEFT, RIGHT, JUMP, FIRE))


def later(emu, state):
    emu.load(state)
    for _ in range(WAIT):
        emu.run(ACTIONS[STILL], FRAMES_PER_STEP)
    return emu.save(), int(emu.memory()[metroid.GAME_MODE])


if __name__ == "__main__":
    run = sys.argv[1]
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 2000
    saves = checkpoints.open_saves(run)
    live = saves.live()
    emu = emulator()
    rng = np.random.default_rng(0)
    sample = rng.choice(live, min(count, len(live)), replace=False)
    groups = collections.defaultdict(list)
    modes = collections.defaultdict(collections.Counter)
    for i in sample:
        s = saves.state(i)
        mode_now = int(emu.memory(s)[metroid.GAME_MODE])
        if deaf(emu, s):
            kind = "deaf"
        else:
            s_later, mode_later = later(emu, s)
            kind = "doomed" if deaf(emu, s_later) else "fine"
            modes[kind + " (mode in 60 steps)"][mode_later] += 1
        groups[kind].append(i)
        modes[kind][mode_now] += 1
    tries = {k: sum(saves.times_chosen[i] for i in v) for k, v in groups.items()}
    all_tries = sum(tries.values())
    print(f"{run}: {len(sample)} sampled live saves of {len(live)}")
    for k, v in groups.items():
        kids = sum(saves.children[i] for i in v)
        print(f"  {k}: {len(v) / len(sample):.1%} of saves, {tries[k] / max(all_tries, 1):.1%} of their tries, "
              f"{kids / max(tries[k], 1):.3f} new saves per try, records {sum(saves.places[i][0] == 'record' for i in v) / len(v):.0%}; "
              f"game mode now {dict(modes[k])}")
    for k, c in modes.items():
        if "60" in k:
            print(f"  {k}: {dict(c)}  (3 = playing, 4 = game over)")
