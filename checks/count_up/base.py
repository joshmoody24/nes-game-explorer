"""
"What if this hit had been another one?" In ordinary tries, a byte moves while she stays in the room: from just before, the same buttons, that byte at each of its 256 values.
Where the game does something else than it did, play on: does something change for good that never changed in the run?
count.py <cores> <seeds a+b+..> <tries a room> <moments a byte> <which: tourian,boss,other:<n>:<dice>[:<source>]> <name=start.sqlite> ..
"""
import one_thread, sys, os, json, time, collections, multiprocessing, numpy as np
import dreams, game, stored_dreams, weak, workers
from controls import FRAMES_PER_STEP
from listening import probe_input
from metroid.cases import spot
from metroid.memory import at, CURRENT_MISSILES, ENERGY_TANKS
from places import SCREEN, room_of
from reckoning import Reckoning
from supplies import even_odds

KEY = {"zebetites": (0x75B, 0x763, 0x76B, 0x773, 0x77B), "mother brain": (0x99,), "kraid": (1035,), "ridley": (1035,)}  # scoring only
TRY = 100  # steps


def moments(copies, tries, most, luck):
    """{(byte, whether it rose): moments}, at most `most` of each, by dice, from different tries. A moment: (state before the step, its button, the try). And how often each came."""
    e, kept, times = workers.emulator(), collections.defaultdict(list), collections.Counter()
    for one in range(tries):
        state = copies[int(luck.integers(len(copies)))]
        e.load(state)
        camera, memory, seen = Reckoning(e, state, (0, 0), {}), e.memory(state).copy(), set()
        for button in [0, *even_odds(luck, TRY)]:
            before = e.save()
            weak.press((button,))
            after = e.save()
            camera.step(after)
            if not (camera.sure and all(abs(moved) < SCREEN / 2 for moved in camera.position)):
                break
            now = e.memory(after)
            changed = np.flatnonzero(now != memory)
            for key in {(int(b), bool(now[b] > memory[b])) for b in changed} - seen:
                seen.add(key)
                times[key] += 1
                if len(kept[key]) < most:
                    kept[key].append((before, int(button), one))
                elif (slot := int(luck.integers(times[key]))) < most:
                    kept[key][slot] = (before, int(button), one)
            memory = now
    return kept, times


def otherwise(byte, moment):
    """(how many of the 256 values change nothing but the byte itself, [the values that come to one same other thing, ..])"""
    e, (before, button, _) = workers.emulator(), moment
    here = int(e.state_offsets([byte])[0])
    ways = collections.defaultdict(list)
    for value in range(256):
        copy = bytearray(before)
        copy[here] = value
        e.load(bytes(copy))
        weak.press((button,))
        memory = e.memory().copy()
        memory[byte] = 0
        ways[memory.tobytes()].append(value)
    real = ways.pop(next(key for key, values in ways.items() if before[here] in values))
    return real, sorted(ways.values(), key=len)


def for_good(byte, moment, values, still, value_of, luck_seed):
    """{value: marks that it leaves and what really happened doesn't}"""
    e, (before, button, _) = workers.emulator(), moment
    here = int(e.state_offsets([byte])[0])

    def left(value):
        luck, copy = np.random.default_rng(luck_seed), bytearray(before)
        copy[here] = before[here] if value is None else value
        e.load(bytes(copy))
        weak.press([button, *even_odds(luck, weak.LOOK)])
        memory = e.memory().copy()
        new = still & (memory ^ value_of)
        new[byte] = 0
        if new.any():
            weak.press(even_odds(luck, weak.LOOK))
            new &= ~(e.memory() ^ memory)
        if new.any() and probe_input(e, e.save())[0] <= game.current().frozen_diff:
            new[:] = 0
        return new, memory

    really, _ = left(None)
    found = {}
    for value in values:
        new, memory = left(value)
        new &= ~really
        if new.any():
            found[value] = [(int(b), int(new[b]), int(memory[b] & new[b])) for b in np.flatnonzero(new)]
    return found


def ask(job):
    source, name, states, known, seed, tries, most = job
    e, luck, t = workers.emulator(), np.random.default_rng((seed, *map(ord, name))), time.time()
    began = e.frames_run
    copies = [copy for state in states for copy in (state, weak.poked(state, known.most))]
    kept, times = moments(copies, tries, most, luck)
    watching = e.frames_run - began
    rows = []
    for (byte, rose), its in sorted(kept.items()):
        for moment in its:
            real, ways = otherwise(byte, moment)
            if len(real) <= 1 and byte not in KEY.get(name, ()):
                continue  # every value comes to something else: no count
            values = [int(luck.choice(way)) for way in ways[:12]]
            found = for_good(byte, moment, values, known.still, known.value, int(luck.integers(1 << 30)))
            rows.append(dict(byte=byte, rose=rose, at=int(e.memory(moment[0])[byte]), one=moment[2], same=len(real), ways=len(ways), asked=values,
                             won={value: marks[:6] for value, marks in found.items()}, sizes=[len(way) for way in ways[:12]]))
    return dict(source=source, room=name, seed=seed, saves=len(states), moving=len(kept), key={hex(b): [times[b, False], times[b, True]] for b in KEY.get(name, ())},
                watching=watching, frames=e.frames_run - began, seconds=round(time.time() - t), rows=rows)


def crowd(wanted, luck):
    """Live saves around lone states of the old chain: random presses from any of them, kept while she lives in that room and the game listens. Hand-picked."""
    e, folder = workers.emulator(), os.path.expanduser("~/explorer/starts/metroid/")
    state = lambda name: open(folder + name, "rb").read()
    if wanted == "mother brain":  # her 8 hits taken back, 3 tanks, 300 energy, 100 missiles, as in tourian/ 4c
        room, saves = (3, 11, 2), [weak.poked(state("known/1e07ce50af83.state"), {0x99: 0, 0x107: 0x30, 0x106: 0, at(ENERGY_TANKS): 3, at(CURRENT_MISSILES): 100})]
    else:
        room, saves = (3, 11, 4), [state("zebetites.state")]
    for _ in range(4000):
        if len(saves) > weak.SAVES:
            break
        e.load(saves[int(luck.integers(len(saves)))])
        weak.press(even_odds(luck, 30))
        save = e.save()
        if spot(e.memory(save)) == room and probe_input(e, save)[0] > game.current().frozen_diff:
            saves.append(save)
    saves = saves[1:]
    print("CROWD", wanted, len(saves), "saves; key bytes at most", [max(int(e.memory(s)[b]) for s in saves) for b in KEY[wanted]], flush=True)
    return saves


def few_of(states, seed):
    return [states[int(i)] for i in np.random.default_rng((seed, 5)).permutation(len(states))[:weak.SAVES]]


def opened(path):
    _, archive, _, _ = stored_dreams.opened_start(path)
    e, live, by = workers.emulator(), np.flatnonzero(archive.active.view()).tolist(), collections.defaultdict(list)
    for i in live:
        state = bytes(archive.state(i))
        where = spot(e.memory(state))
        name = {(2, 29, 8): "kraid", (4, 29, 16): "ridley", (4, 29, 17): "ridley"}.get(where, room_of(archive.places[i]))
        by[name].append(state)
    return weak.known(archive, live), by
