"""
Which of several skills does most damage, with nobody saying what can be damaged. A door's or an enemy's health is a byte that loses the same amount shot
after shot, and nothing in the same moments without the press; there the supply is taken away by hand, so that whatever only shows how much is left falls in
both. It is looked for room by room: elsewhere the byte may be another thing's. The skills are then played as tries press them where something has health,
beside presses without any skill. The states changed by hand are thrown away here.
"""
import collections
import functools
import itertools
import math

import numpy as np

import game
import skills
from controls import FRAMES_PER_STEP, actions, pickable
from explorers import Settings, held_and_drawn
from nes import SPRITE_PAGE

PRESSES = actions(True)
SHOTS = 3
REST = 25  # steps after a shot, for it to arrive and for what it sets off to be over
LOOKED_AT, PLAYED = 2000, 2000  # budgets: saves shot from to find the rooms, and again in those; tries of each candidate
NO_SKILL = ""  # ordinary presses: one of the candidates


def most_damage(archive, rooms, byte, candidates, rng, map_):
    """(the candidate, the text of a skill's pieces, that does most damage by spending the supply byte; "": presses without a skill do as much; None: nothing it damages
    was found, or in too few saves to say; why). rooms: a list of saves each. map_: as supplies.supply_test's. Chosen on half of the saves of the rooms where
    something has health, and its lead over no skill counted on the other half."""
    offset = int(_emulator().state_offsets([byte])[0])
    turns = [(room, i) for turn in itertools.zip_longest(*([(room, i) for i in saves] for room, saves in enumerate(rooms))) for room, i in filter(None, turn)]
    armed = lambda among=range(len(rooms)): ((room, i) for room, i in turns if room in among and archive.state(i)[offset] >= SHOTS)
    health, shots = with_health(archive, armed, byte, offset, [*dict.fromkeys(steps for text in candidates for _, steps in skills.read(f"{byte} by {text}")[0].pieces)], rng, map_)
    if not health:
        return None, f"nothing it damages was found, by {shots} times three shots"
    there = [*armed(health)]
    chosen_on, led_on = (plays(archive, health, half) for half in (there[::2], there[1::2]))
    does = lambda candidate, tries: np.array(list(map_(functools.partial(damage, skills.read(f"{byte} by {candidate}" if candidate else NO_SKILL)), tries)))
    done = {candidate: does(candidate, chosen_on).mean() for candidate in (NO_SKILL, *candidates)}
    best = max(done, key=done.get)
    lead = does(best, led_on) - does(NO_SKILL, led_on)
    by_save = [(i, lead[k::len(there[1::2])].sum()) for k, (_, i) in enumerate(there[1::2])]
    more, less = ([i for i, gain in by_save if sign * gain > 0] for sign in (1, -1))
    said = (f"does {done[best]:.2f} of damage a try, no skill {done[NO_SKILL]:.2f}, in {len(health)} rooms where something has health (bytes "
            f"{', '.join(map(str, sorted({b for known in health.values() for b in known})))}); more than no skill from {len(more)} other saves, less from {len(less)}")
    if best != NO_SKILL and not seldom_luck(witnesses([*more, *less], archive.parents), 0):
        return None, f"{said}: too few to say"
    return (best if seldom_luck(witnesses(more, archive.parents), len(less)) else NO_SKILL), said


def plays(archive, health, saves):
    """PLAYED // 2 tries, for damage and comes_and_goes: from saves (room, save) in turns."""
    return [(archive.state(i), health[room], seed) for seed, (room, i) in enumerate(itertools.islice(itertools.cycle(saves), PLAYED // 2))]


def with_health(archive, armed, byte, offset, pieces, rng, map_):
    """({room: {byte: what a hit takes, by weapon}} of the rooms where something has health, how many saves it was looked for from). armed(rooms): the saves
    there that can fire. pieces: what may spend the supply byte. offset: its place in a state."""
    def shoot(shots):  # (room, save, which piece first: one may miss everywhere)
        found = map_(functools.partial(shot, byte, offset), ((pieces[k:] + pieces[:k], archive.state(i)) for *_, i, k in shots))
        return [(room, i, each) for (room, i, _), each in zip(shots, found) if each]
    first = [(room, i, int(rng.integers(len(pieces)))) for room, i in itertools.islice(armed(), LOOKED_AT)]
    seen, done = shoot(first), set(first)
    where = {room for room, _, (hits, _) in seen if hits}
    seen += shoot([each for room, i in armed(where) for k in range(len(pieces)) if (each := (room, i, k)) not in done][:LOOKED_AT])
    health = {room: known for room in where if (known := healths([each for each in seen if each[0] == room], archive.parents))}
    # Her own position falls evenly too, as a skill that walks is pressed again and again; but it comes back as readily.
    moves = collections.Counter(itertools.chain.from_iterable(map_(comes_and_goes, plays(archive, health, [*armed(health)]))))
    stays = lambda b: not moves[b, 1] or seldom_luck(moves[b, -1], moves[b, 1])
    return {room: kept for room, known in health.items() if (kept := {b: sizes for b, sizes in known.items() if stays(b)})}, len(seen)


def healths(seen, parents):
    """{byte: what shots take of it, by weapon} of one room, from its shots (room, save, what shot says): what lost the same shot after shot more often than
    it changed otherwise, by more than luck."""
    hits, otherwise = collections.defaultdict(dict), collections.Counter()
    for _, i, (hit, changed) in seen:
        for byte, size in hit.items():
            hits[byte][i] = size
        otherwise.update(changed)
    return {byte: set(by_save.values()) for byte, by_save in hits.items() if seldom_luck(witnesses(by_save, parents), otherwise[byte])}


def witnesses(saves, parents):
    """How many of saves don't come straight from another of them: a save and the next on its line saw the same."""
    known = set(saves)
    return sum(int(parents[i]) not in known for i in saves)


def seldom_luck(better, worse):
    """Whether as many coins fall this way at most one time in 20."""
    return sum(math.comb(better + worse, k) for k in range(better, better + worse + 1)) / 2 ** (better + worse) < 0.05


def tried(known, state, seed):
    """The memory before and after each step of a try from state that presses the skills known as tries do (explorers.drawn_try), or none."""
    emulator, profile, rng = _emulator(), game.current(), np.random.default_rng(seed)
    choices = pickable(PRESSES)
    presses = held_and_drawn(rng, np.full(choices, 1 / choices), rng.choice(choices), profile.repeat_probability - rng.random() * profile.repeat_spread, known)
    next(presses)
    emulator.load(state)
    memory = emulator.memory(state).copy()
    for _ in range(Settings().steps_per_segment):
        emulator.run(PRESSES[presses.send(memory)], FRAMES_PER_STEP)
        before, memory = memory, emulator.memory(emulator.save()).copy()
        yield before, memory


def comes_and_goes(play):
    """[(byte, 1 or -1)] each time one of the healths of play (as for damage) went up or down by what a hit takes, without a skill."""
    state, health, seed = play
    return [(byte, int(np.sign(change))) for before, after in tried((), state, seed) for byte, sizes in health.items()
            if abs(change := int(after[byte]) - int(before[byte])) in sizes]


def damage(known, play):
    """What the skills known, or none, do in a try from play: (a state, {byte: what a hit takes, by weapon}, a seed). What one thing lost, in hits of the weapon
    that takes most, counts as its square: health must go in one try, as it comes back or she has to leave."""
    state, health, seed = play
    lost, gone = collections.Counter(), set()
    for before, after in tried(known, state, seed):
        for byte in health.keys() - gone:
            if lost[byte] and before[byte] <= max(health[byte]) and after[byte] != before[byte]:  # the last hit: the byte is free for something else
                lost[byte] += int(before[byte])
                gone.add(byte)
            elif (fell := int(before[byte]) - int(after[byte])) in health[byte]:
                lost[byte] += fell
    return sum((total / max(health[byte])) ** 2 for byte, total in lost.items())


def _emulator():
    import workers
    return workers.emulator()


def played(emulator, state, steps):
    emulator.load(state)
    for press in steps:
        emulator.run(press, FRAMES_PER_STEP)
    return emulator.save()


def shot(byte, offset, play):
    """({byte: what each shot that hit took}, the bytes that changed otherwise) by SHOTS shots from a state, each by the first of pieces that spends the supply
    byte there (play: the pieces, the state), or None: none does. offset: that byte's place in a state."""
    pieces, state = play
    emulator = _emulator()
    before = emulator.memory(state).copy()
    fired, idle, lost = state, state, []
    for _ in range(SHOTS):
        spends = lambda after: after[offset] < fired[offset] and not game.current().game_over(emulator.view(after))
        piece, fired = next(((piece, after) for piece in pieces if spends(after := played(emulator, fired, (*piece, *[0] * REST)))), (None, None))
        if piece is None:
            return None
        idle = played(emulator, idle, [press & ~piece[-1] for press in piece])
        idle = played(emulator, idle[:offset] + fired[offset:offset + 1] + idle[offset + 1:], [0] * REST)
        lost.append(emulator.memory(idle).astype(int) - emulator.memory(fired))
    took = np.diff(lost, axis=0, prepend=0)
    size = took.max(0)
    size[SPRITE_PAGE] = 0  # only a picture
    same = (size > 0) & ((took == 0) | (took == size)).all(0) & (emulator.memory(idle) == before)
    hit = same & ((took == size).sum(0) > 1)
    return {int(b): int(size[b]) for b in np.flatnonzero(hit)}, np.flatnonzero(np.any(lost, axis=0) & ~same).tolist()
