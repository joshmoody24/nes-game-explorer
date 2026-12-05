"""
Things random play spends (ammo, health; in other games bombs, keys, rupees), found without knowing the
game, for hoarding (see explorers.Settings.keep_more). A spendable byte, over recorded random play:
- drops in small steps far more often than it rises (counters and timers rise and wrap),
- changes rarely (a level that holds for long stretches; per-object bytes tick constantly),
- survives scene changes (steps where much of memory changes at once, like a room loading),
- depends on what I do: from a state holding some of it, random plays disagree on whether it drops (a timer
  drops whatever is pressed), judged only where there is some to spend (controllable; also what go_explore's
  --richer-ground uses on the learned hoard list: on gen9, held missiles and energy pass, 26 of 32 learned
  spendables, timers and counters, never disagree; checks/controllable_probe.py, Dec 5).
"""

import numpy as np

import workers
from controls import FRAMES_PER_STEP, actions, pickable

PLAY_STEPS = 120
CONTROL_STARTS = 6000
CONTROL_SHARE = 0.05  # controllable: random plays from a holding state disagree on a drop in this share of states
REPEAT = 0.9  # a random play keeps its button this often per step, as tries mostly do


def disagree(emulator, state, columns, rng, plays, steps):
    """For each memory column: whether random plays from state disagree on whether it drops."""
    buttons = actions(True)
    emulator.load(state)
    before = emulator.memory()[columns].astype(int)
    dropped = []
    for _ in range(plays):
        emulator.load(state)
        action = rng.integers(pickable(buttons))
        for _ in range(steps):
            if rng.random() > REPEAT:
                action = rng.integers(pickable(buttons))
            emulator.run(buttons[action], FRAMES_PER_STEP)
        dropped.append(emulator.memory()[columns].astype(int) < before)
    dropped = np.array(dropped)
    return dropped.any(axis=0) & ~dropped.all(axis=0)


def controllable(emulator, states, columns, rng, plays=10, steps=30):
    """For each column, the share of states (each holding some of it) from which random plays disagree on a drop."""
    return np.mean([disagree(emulator, state, columns, rng, plays, steps) for state in states], axis=0) if states else np.zeros(len(columns))


def _paired(task):
    """In a worker: for each state, (which memory bytes it holds some of, which random plays disagree on dropping)."""
    states, seed = task
    emulator, rng = workers.emulator(), np.random.default_rng(seed)
    columns = np.arange(len(emulator.memory(states[0]))) if states else np.arange(0)
    held = [emulator.memory(state) > 0 for state in states]
    differs = [disagree(emulator, state, columns, rng, 2, PLAY_STEPS) for state in states]
    return held, differs


def scores(emulator, recordings):
    """(score per memory byte, higher = more like a spendable, 0 = not; largest value seen per byte)."""
    from experience import build
    replayed = build(emulator, recordings[:3000], np.arange(len(emulator.memory())))
    changes = np.concatenate([np.diff(replayed.recording(r)[0].astype(np.int16), axis=0)
                              for r in range(len(replayed.start_states))])
    decreases, increases = (changes < 0).mean(0), (changes > 0).mean(0)
    small = (np.abs(changes) <= 16).mean(0)
    changed_share = (changes != 0).mean(1)
    scene_changes = changed_share >= np.quantile(changed_share, 0.995)
    reset_rate = (changes[scene_changes] != 0).mean(0)
    rare = (decreases + increases) < 0.002
    # Many starts: a resource may be held in only a few percent of them, and control is judged only there.
    starts = [state for state, _ in recordings[:CONTROL_STARTS]]
    chunks = [starts[i:i + 50] for i in range(0, len(starts), 50)]
    results = list(workers.map(_paired, [(c, k) for k, c in enumerate(chunks)]))
    held = np.array([h for result, _ in results for h in result])
    differs = np.array([d for _, result in results for d in result])
    controllable = (held & differs).sum(0) / np.maximum(held.sum(0), 1)
    # Gates: mostly decreasing, in small steps, rarely, surviving scene changes. Ranked by control: the most
    # spendable things are the ones my actions most reliably change when I have some.
    gates = (decreases > 1e-4) & (decreases > 2 * increases) & (small > 0.999) & (reset_rate < 0.05) & rare
    score = np.where(gates, controllable, 0)
    return score, replayed.observations.max(0)


def detect(emulator, recordings, count=4, seed=0):
    """The count most spendable-looking bytes, as "index:scale" terms for Settings.keep_more."""
    recordings = list(recordings)
    np.random.default_rng(seed).shuffle(recordings)
    score, largest = scores(emulator, recordings)
    return [f"{b}:{max(1, int(largest[b]))}" for b in np.argsort(-score)[:count] if score[b] > 0]
