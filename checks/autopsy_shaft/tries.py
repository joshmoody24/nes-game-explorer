"""
What happens to tries from the top of a stuck archive's shaft. From the snapshot's highest live saves (heights.py),
many explorer-like tries (50 steps, keep the last button with probability 0.90-0.99, as explorers.py), each followed by
SETTLE idle steps, classified by where Samus ends up (tracked camera height, settled) and whether she lives:
  died      not playing once settled (game over / dying)
  new top   settled higher than any save of the archive (true heights, heights.py)
  climbed   settled >= 64 px higher than where idling from the save leaves her (a ledge up)
  fell      settled >= 64 px lower than that
  stayed    neither
Also: did any step of the try stand in a dead-reckoned 16 px cell the archive doesn't hold (the explorer would keep
that step as a new save), and was that cell above the archive's top? --energy E pokes Samus's energy to E first,
to separate "too weak to survive" from "can't climb". --state FILE starts from one state instead (e.g. gen6's route).
Usage: python checks/autopsy_shaft/tries.py <snapshot> [--saves 10] [--tries 200] [--energy E] [--state FILE]
"""
import argparse
import json
import os
from collections import Counter
from multiprocessing import get_context

import numpy as np

from controls import FRAMES_PER_STEP, actions, pickable
from emulator import Emulator
from explorers import GAME, ROM, SCROLL_RANGE, moved
from metroid import GAME_MODE, PLAYING, energy_of

STEPS, SETTLE, KEEP, SPREAD = 50, 60, 0.99, 0.09


def with_energy(emulator, state, energy):
    """state with Samus's energy set (BCD: $0107 low nibble tens, $0106 high nibble ones)."""
    poked = bytearray(state)
    tens, ones = emulator.state_offsets([0x107, 0x106])
    poked[tens] = (poked[tens] & 0xF0) | energy // 10
    poked[ones] = (poked[ones] & 0x0F) | (energy % 10) << 4
    return bytes(poked)


def world(emulator, camera, previous_scroll):
    """The player's world position as the explorer dead-reckons it (camera moved + on-screen position)."""
    state = emulator.save()
    scroll = emulator.scroll(state)
    camera = moved(camera, previous_scroll, scroll, 16)
    view = emulator.view(state)
    on_screen = ((int(view[782]) - scroll[0]) % 256, (int(view[781]) - scroll[1]) % 240)
    return (camera[0] + on_screen[0], camera[1] + on_screen[1]), camera, scroll


def tries(task):
    state, start_cell, known, top_cell, at_save, settled, top_settled, seeds = task
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    buttons = actions(True)
    out = []
    for seed in seeds:
        rng = np.random.default_rng(seed)
        p = KEEP - rng.random() * SPREAD
        action = rng.integers(pickable(buttons))
        emulator.load(state)
        camera = scroll = emulator.scroll(state)
        (x0, y0), camera, scroll = world(emulator, camera, scroll)
        new_cell = above_top = False
        peak = 0
        for step in range(STEPS + SETTLE):
            if step < STEPS and rng.random() > p:
                action = rng.integers(pickable(buttons))
            emulator.run(buttons[action] if step < STEPS else 0, FRAMES_PER_STEP)
            (x, y), camera, scroll = world(emulator, camera, scroll)
            if step < STEPS:
                peak = max(peak, y0 - y)
                if start_cell is not None and emulator.ram[GAME_MODE] == PLAYING:
                    cell = (start_cell[0] + (x - x0 + 8) // 16, start_cell[1] + (y - y0 + 8) // 16)
                    if cell not in known:
                        new_cell = True
                        above_top = above_top or cell[1] < top_cell
        m = emulator.memory()
        gain = at_save + y0 - y - settled  # vs where idling from the save leaves her (a top save is often mid-jump)
        if m[GAME_MODE] != PLAYING:
            outcome = "died"
        elif gain >= 64:
            outcome = "climbed"
        elif gain <= -64:
            outcome = "fell"
        else:
            outcome = "stayed"
        if outcome != "died" and at_save + y0 - y > top_settled + 16:
            outcome = "new top"
        out.append({"outcome": outcome, "gain": int(gain), "peak": int(peak), "new_cell": new_cell, "above_top": above_top,
                    "energy": energy_of(m)})
    return out


def summary(name, rows):
    n = len(rows)
    c = Counter(r["outcome"] for r in rows)
    alive_new = sum(r["new_cell"] and r["outcome"] != "died" for r in rows)
    print(f"{name}: {n} tries  died {c['died'] / n:5.1%}  climbed {c['climbed'] / n:5.1%}  fell {c['fell'] / n:5.1%}  "
          f"stayed {c['stayed'] / n:5.1%}  NEW TOP {c['new top'] / n:5.1%} (of which peaked >= 64 px mid-try {sum(r['outcome'] == 'stayed' and r['peak'] >= 64 for r in rows) / n:5.1%})  "
          f"| any new cell {sum(r['new_cell'] for r in rows) / n:5.1%} (and lived {alive_new / n:5.1%})  "
          f"new cell above top {sum(r['above_top'] for r in rows) / n:5.1%}  mean settled gain {np.mean([r['gain'] for r in rows]):6.1f}", flush=True)


if __name__ == "__main__":
    import checkpoints
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot")
    parser.add_argument("--saves", type=int, default=10)
    parser.add_argument("--tries", type=int, default=200)
    parser.add_argument("--energy", type=int)
    parser.add_argument("--state")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    tag = args.snapshot.replace("/", "_")
    saves = checkpoints.open_saves(args.snapshot)
    known = {(p[3], p[4]) for i in saves.live() for p in [saves.places[i]] if p[0] == "scroll"}
    shaft = [r for r in map(json.loads, open(f"runs/autopsy_shaft/{tag}.heights.jsonl")) if r["alive"] and r["place"][0] == "scroll"]
    top_cell = min(r["place"][4] for r in shaft)
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    if args.state:
        state = open(args.state, "rb").read()
        emulator.load(state)
        camera = scroll = emulator.scroll(state)
        (_, y0), camera, scroll = world(emulator, camera, scroll)
        for _ in range(60):
            emulator.run(0, FRAMES_PER_STEP)
            (_, y), camera, scroll = world(emulator, camera, scroll)
        starts = [(args.state, state, None, 0, y0 - y)]
    else:
        starts = [(f"save {r['i']} (settled height {r['settled']}, energy {r['energy']}, tried {r['tries']}x)", saves.state(r["i"]),
                   tuple(r["place"][3:5]), r["height"], r["settled"]) for r in shaft[:args.saves]]
    top_settled = max(r["settled"] for r in shaft) if not args.state else 10 ** 6
    print(f"{args.snapshot}: top dead-reckoned cell y {top_cell}, top settled height {top_settled}; energy poke {args.energy}")
    everything = []
    with get_context("spawn").Pool(args.workers) as pool:
        for k, (name, state, cell, at_save, settled) in enumerate(starts):
            if args.energy is not None:
                state = with_energy(emulator, state, args.energy)
            seeds = [range(k * 100000 + w, k * 100000 + args.tries, args.workers) for w in range(args.workers)]
            rows = sum(pool.map(tries, [(state, cell, known, top_cell, at_save, settled, top_settled, list(s)) for s in seeds]), [])
            summary(name, rows)
            everything += rows
    summary("ALL", everything)
