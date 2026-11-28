"""Learn a game's inventory bytes once, from saves of earlier generic-place runs (no labels, no game knowledge):
a rarely changing byte is inventory if, reset to its usual value, random play loses ground it reaches only with the
current value (it opens ground; enemy and object states just shift reach around). Writes cache/inventory_bytes.json.
Usage: python -m checks.learn_inventory <run> [<run> ...]   (Metroid addresses printed only to grade the answer)"""
import json, os, pickle, sys, zlib
from collections import Counter
from pathlib import Path
import numpy as np
from controls import FRAMES_PER_STEP, actions
from emulator import Emulator
from explorers import ROM

RARE, SAVES_PER_BYTE, ROLLOUTS, STEPS, KEEP, COLLAPSE = 0.001, 8, 12, 60, 0.05, 0.3
e = Emulator(os.environ['QUICKNES_CORE'], ROM)
buttons = actions(True)
rng = np.random.default_rng(0)
pool = []
for run in sys.argv[1:]:
    states = pickle.loads(zlib.decompress((Path('runs') / run / 'checkpoint.pkl.z').read_bytes()))['states']
    pool += [states[i] for i in rng.choice(len(states), min(300, len(states)), replace=False)]
memories = np.array([e.memory(s) for s in pool])
changes, steps = np.zeros(memories.shape[1]), 0
for i in rng.choice(len(pool), 60, replace=False):
    e.load(pool[i]); prev = e.memory(); a = rng.integers(len(buttons))
    for _ in range(150):
        if rng.random() > 0.9: a = rng.integers(len(buttons))
        e.run(buttons[a], FRAMES_PER_STEP); m = e.memory(); changes += m != prev; prev = m; steps += 1
share = np.load('cache/poke_share.npy')
candidates = [b for b in range(memories.shape[1]) if changes[b] / steps < RARE and share[b] >= 0.05 and len(set(memories[:, b])) > 1]
print(len(pool), 'saves pooled from', len(sys.argv) - 1, 'runs;', len(candidates), 'rare candidate bytes', flush=True)
offsets = e.state_offsets(np.arange(memories.shape[1]))
from contingency import player_bytes
player = player_bytes(e, pool[0], np.random.default_rng(1), True, 1)  # found by contingency, as the explorer does
print('player bytes (contingency):', player, flush=True)

def reach(state, seed):
    r, cells = np.random.default_rng(seed), set()
    for _ in range(ROLLOUTS):
        e.load(state); a = r.integers(len(buttons))
        for _ in range(STEPS):
            if r.random() > 0.9: a = r.integers(len(buttons))
            e.run(buttons[a], FRAMES_PER_STEP); now = e.save(); v = e.view(now)
            cells.add(tuple(int(v[b]) // 8 for b in player) + tuple(s // 64 for s in e.scroll(now)))
    return cells

scores = {}
for b in candidates:
    usual = Counter(memories[:, b].tolist()).most_common(1)[0][0]
    unusual = [i for i in range(len(pool)) if memories[i, b] != usual]
    picks = [unusual[i] for i in rng.choice(len(unusual), min(SAVES_PER_BYTE, len(unusual)), replace=False)]
    values = []
    for k, i in enumerate(picks):
        reset = bytearray(pool[i]); reset[offsets[b]] = usual
        base, other = reach(pool[i], k), reach(bytes(reset), k)
        values.append((len(base - other) - len(other - base)) / max(len(base), 1))
    scores[b] = float(np.mean(values))
ranked = sorted(scores, key=lambda b: -scores[b])
print('top candidates (byte: mean asymmetric score):', [(b, round(scores[b], 3)) for b in ranked[:8]])
# A reset losing more than COLLAPSE of the ground on average broke the game (graphics bank, game mode): not inventory.
# Keep the rest that open at least KEEP of the ground on average.
chosen = [b for b in ranked if KEEP <= scores[b] <= COLLAPSE]
print('learned inventory bytes:', chosen, '| (Metroid items byte is 4216)')
Path('cache/inventory_bytes.json').write_text(json.dumps(chosen))
