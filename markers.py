"""
Which bytes are progress markers (--markers): they say a save is further along, though they are neither items (gained for
good) nor supplies (spent and refilled). A marker counts steps up from a resting value and falls back to it at once; play
raises it, waiting doesn't; and from a save holding it, the same presses show more screens than with it put back to rest.
Zelda's Lost Woods is one screen that repeats, and only such a byte says how many right turns a save has taken.
"""
import functools

import numpy as np
from scipy.stats import binomtest, fisher_exact

import game
from controls import ACTIONS, FRAMES_PER_STEP, pickable
from looks import screen_look

EXAMINED = 8000  # saves whose step from their parent is read to find step counters
RISES = 5  # fewest rises seen, for a byte's steps to say anything
RISE_SITES, RISE_TRIES = 30, 4
HOLDERS = 60  # saves holding the most of a byte, whose tries are compared
PAIRS_AT_ONCE, MOST_PAIRS = 1500, 6000  # from three right turns of three, 1 try in 160 leaves the Lost Woods
TRY_STEPS, LOOK_EVERY = 150, 10
SURE = 0.01


def step_counters(before, after):
    """{byte: its resting value} of the bytes that count steps, before and after being memories of saves and of their
    children: rises are by one, falls go back to one value, and three values or more are seen."""
    moved = np.flatnonzero(np.any(before != after, axis=0))
    before, after = before[:, moved].astype(np.int16), after[:, moved].astype(np.int16)
    mostly = game.current().one_way
    ups, ones = np.sum(after > before, axis=0), np.sum(after - before == 1, axis=0)
    found = {}
    for b in np.flatnonzero((ups >= RISES) & (ones >= mostly * ups)):
        falls = after[after[:, b] < before[:, b], b]
        landings, times = np.unique(falls if len(falls) else before[:, b].min(keepdims=True), return_counts=True)
        if times.max() >= mostly * times.sum() and len(np.unique(after[:, b])) >= 3:
            found[int(moved[b])] = int(landings[times.argmax()])
    return found


def raised_by_play(byte, map_, sites):
    """Whether random play from the saves raises byte far more often than pressing nothing for as long."""
    rose = np.array(list(map_(functools.partial(_rises, byte), [(s, seed) for s in sites for seed in range(RISE_TRIES)])))
    idle, played = rose.sum(axis=0)
    return fisher_exact([[played, len(rose) - played], [idle, len(rose) - idle]], alternative="greater")[1] < SURE


def leads_further(offset, rest, map_, sites):
    """Whether tries from the saves show more screens than the same presses with the byte at offset in the state at rest.
    None: they lean that way, too seldom to be sure."""
    further = less_far = 0
    for first in range(0, MOST_PAIRS, PAIRS_AT_ONCE):
        jobs = [(sites[seed % len(sites)], offset, rest, seed) for seed in range(first, first + PAIRS_AT_ONCE)]
        for held, rested in map_(_screens_of_pair, jobs):
            further += held > rested
            less_far += held < rested
        if further < max(1, game.current().spent_ratio * less_far):
            return False
        if binomtest(further, further + less_far).pvalue < SURE:
            return True
    return None


def candidates(emulator, archive, rng):
    """({byte: its resting value} of the step counters among the live saves, {byte: saves a child rose from}, {byte: the
    saves holding the most of it})."""
    live = np.flatnonzero(archive.active.view())
    children = [c for c in rng.permutation(live).tolist() if archive.parents[c] >= 0 and archive.active[archive.parents[c]]][:EXAMINED]
    if not children:
        return {}, {}, {}
    memory = lambda i: emulator.memory(archive.state(i)).copy()
    parents = [archive.parents[c] for c in children]
    before, after = np.array([memory(p) for p in parents]), np.array([memory(c) for c in children])
    rests = step_counters(before, after)
    raised = {b: [parents[k] for k in np.flatnonzero(after[:, b] > before[:, b])[:RISE_SITES]] for b in rests}
    counters = list(rests)
    held = np.array([emulator.view(archive.state(i)).take(counters) for i in live]) if counters else np.zeros((len(live), 0))
    most = {}
    for b, values in zip(counters, held.T):
        highest = np.argsort(-values.astype(np.int16), kind="stable")[:HOLDERS]
        most[b] = [int(live[k]) for k in highest if values[k] != rests[b]]
    return rests, raised, most


def marker_test(emulator, archive, found, map_):
    """Verdicts.judge's test of a step counter; found: what candidates found."""
    rests, raised, most = found

    def test(byte):
        states = lambda saves: [archive.state(i) for i in saves]
        if not most[byte]:
            return None, "no save holds it now"
        if not raised_by_play(byte, map_, states(raised[byte])):
            return False, "no marker (it rises about as often when nothing is pressed)"
        further = leads_further(emulator.state_offsets([byte])[0], rests[byte], map_, states(most[byte]))
        return further, {True: "marker (the same presses show more screens with it than with it back at rest)",
                         False: "no marker (the same presses show no more screens with it)",
                         None: "tries with it seldom show more screens"}[further]
    return test


def _rises(byte, job):
    """(whether byte rose while nothing was pressed, while buttons were) from a save, on this process's emulator."""
    import workers
    state, seed = job
    emulator, presses = workers.emulator(), _presses(seed)

    def rose(buttons):
        emulator.load(state)
        values = [int(emulator.memory()[byte])]
        for press in buttons:
            emulator.run(press, FRAMES_PER_STEP)
            values.append(int(emulator.memory()[byte]))
        return any(now > was for was, now in zip(values, values[1:]))
    return rose([0] * len(presses)), rose(presses)


def _screens_of_pair(job):
    """How many screens the same presses show from a save, and from it with the byte at rest."""
    state, offset, rest, seed = job
    rested = bytearray(state)
    rested[offset] = rest
    return _screens(state, seed), _screens(bytes(rested), seed)


def _screens(state, seed):
    import workers
    emulator = workers.emulator()
    emulator.load(state)
    seen, camera = set(), None
    for step, press in enumerate(_presses(seed), 1):
        emulator.run(press, FRAMES_PER_STEP)
        if step % LOOK_EVERY == 0:
            now = emulator.save()
            was, camera = camera, emulator.scroll(now)
            if camera == was:  # half-scrolled screens are no screens of their own
                seen.add(screen_look(emulator.nametable(now), camera))
    return len(seen)


def _presses(seed):
    """A try's presses: each held for a while, as the explorer's are."""
    rng = np.random.default_rng(seed)
    pressed = np.repeat(rng.integers(pickable(ACTIONS), size=TRY_STEPS), rng.integers(1, 16, size=TRY_STEPS))[:TRY_STEPS]
    return [ACTIONS[p] for p in pressed]
