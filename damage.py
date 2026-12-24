"""
Which of several skills does most damage, with nobody saying what can be damaged. A door's or an enemy's health is a byte that loses the same amount shot
after shot, but not in the same moments without the shot, nor in presses that shoot nothing. In those moments the supply is lowered by hand, so what shows how
much is left falls there too; a game that counted its display down by itself would fool this. Health is looked for room by room: elsewhere the byte may be
another thing's. The skills are then played as tries press them where something has health, beside tries without any. States changed by hand are thrown away here.
"""
import collections
import functools
import itertools
import math

import numpy as np

import explorers
import game
import skills
import workers
from controls import FRAMES_PER_STEP, actions, pickable
from nes import SPRITE_PAGE
from supplies import even_odds

PRESSES = actions(True)
SHOTS = 3
REST = 25  # steps after a shot, for it to arrive and for what it sets off to be over
SHOT_FROM, TRIES = 2000, 1000  # budgets: times it is shot to find the rooms where something has health, and again in those; tries of each skill
NO_SKILL = ""


def most_damage(archive, rooms, byte, candidates, rng, map_):
    """(the candidate, a skill's text, that does most damage by spending the supply byte; "": none of them does more than no skill; None: can't say; why).
    rooms: a list of saves each. map_: as supplies.supply_test's. Health is looked for, and the candidate chosen, on half of the saves; its lead over no
    skill counts on the others. A line of play speaks once, by its last armed save."""
    offset = int(workers.emulator().state_offsets([byte])[0])
    last = set(archive.ends_of_lines([i for saves in rooms for i in saves if archive.state(i)[offset] >= SHOTS]))
    armed = [[i for i in saves if i in last] for saves in rooms]
    pieces = [*dict.fromkeys(steps for text in candidates for _, steps in skills.read(text)[0])]
    health, shots = with_health(archive, [saves[::2] for saves in armed], byte, offset, pieces, rng, map_)
    if not health:
        return None, f"nothing it damages was found, from {shots} times {SHOTS} shots"
    does = lambda skill, half: _by_save(archive, health, [saves[half::2] for saves in armed], skill, map_)
    done = {skill: np.mean([*does(skill, 0).values()]) for skill in (NO_SKILL, *candidates)}
    best = max(candidates, key=done.get)
    alone = does(NO_SKILL, 1)
    leads = [np.sign(amount - alone[i]) for i, amount in does(best, 1).items()]
    more, less = leads.count(1), leads.count(-1)
    said = (f"does {done[best]:.2f} of damage a try, no skill {done[NO_SKILL]:.2f}, in {len(health)} rooms where something has health (bytes "
            f"{', '.join(map(str, sorted({b for known in health.values() for b in known})))}); more than no skill from {more} other saves, less from {less}")
    return best if seldom_luck(more, less) else NO_SKILL if seldom_luck(less, more) else None, said


def seldom_luck(better, worse):
    """Whether as many coins fall this way at most one time in 20."""
    return sum(math.comb(better + worse, k) for k in range(better, better + worse + 1)) / 2 ** (better + worse) < 0.05


def in_turns(rooms):
    """(room number, save) of rooms, a list of saves each: one save of each room, then the next of each."""
    return [each for turn in itertools.zip_longest(*([(room, i) for i in saves] for room, saves in enumerate(rooms))) for each in turn if each]


def with_health(archive, rooms, byte, offset, pieces, rng, map_):
    """({number of a room where something has health: {byte: what a hit takes, by weapon}}, how many times it was shot for). pieces: what may spend the supply
    byte. offset: its place in a state."""
    def look(rooms):
        saves = [*itertools.islice(itertools.cycle(in_turns(rooms)), SHOT_FROM)]
        seeds = rng.integers(2 ** 32, size=len(saves)).tolist()
        return [*zip(saves, map_(functools.partial(on_a_walk, byte, offset, pieces), ((archive.state(i), seed) for (_, i), seed in zip(saves, seeds))))]
    seen = look(rooms)
    where = {room for (room, _), (hits, *_) in seen if hits}
    seen += look([saves if room in where else [] for room, saves in enumerate(rooms)])
    unfired = collections.defaultdict(set)
    for (_, i), (*_, falls) in seen:
        for fall in falls:
            unfired[fall].add(i)
    health = {room: known for room in where if (known := healths([(i, *said) for (there, i), (*said, _) in seen if there == room], unfired))}
    return health, len(seen)


def healths(seen, unfired):
    """{byte: what shots take of it, by weapon} of one room: what more saves speak for than against, by more than luck. seen: (save, what each shot took, what
    changed otherwise) from there. unfired: {(byte, how much it fell): the saves of any room where it did in presses that spent nothing}. In a room where
    walking always hurts only the others show that where she stands falls anyway. Less than a shot takes doesn't count: a beam hurts too, and spends nothing."""
    hits, against = collections.defaultdict(dict), collections.defaultdict(set)
    for i, hit, changed in seen:
        for byte, size in hit.items():
            hits[byte][i] = size
        for byte in changed:
            against[byte].add(i)
    sizes = {byte: set(by_save.values()) for byte, by_save in hits.items()}
    no_health = lambda byte: against[byte].union(*(unfired.get((byte, size), ()) for size in sizes[byte]))
    return {byte: sizes[byte] for byte, by_save in hits.items() if seldom_luck(len(by_save), len(no_health(byte)))}


def on_a_walk(byte, offset, pieces, play):
    """What shot says from where some presses at even odds lead (play: a state, a seed), pieces in random order: one spot, or one piece, may miss everywhere."""
    state, seed = play
    rng = np.random.default_rng(seed)
    steps = int(rng.integers(1, explorers.Settings().steps_per_segment))
    there = _played(workers.emulator(), state, [PRESSES[button] for button in even_odds(rng, steps)])
    return shot(byte, offset, [pieces[k] for k in rng.permutation(len(pieces))], there)


def shot(byte, offset, pieces, state):
    """What SHOTS shots from a state say, each by the first of pieces that spends the supply byte there: ({byte: what each shot that hit took}, the bytes that
    changed otherwise, [(byte, how much it fell)] in presses that spent nothing). offset: the supply's place in a state."""
    emulator = workers.emulator()
    memory = lambda after: emulator.memory(after).astype(int)
    fired, idle, lost, unfired = state, state, [], []
    for _ in range(SHOTS):
        for piece in pieces:
            after = _played(emulator, fired, (*piece, *[0] * REST))
            if after[offset] < fired[offset] and not game.current().game_over(emulator.view(after)):
                break
            fell = memory(fired) - memory(after)
            unfired += [(int(b), int(fell[b])) for b in np.flatnonzero(fell > 0)]
        else:
            return {}, [], unfired
        fired = after
        idle = _played(emulator, idle, [press & ~piece[-1] for press in piece])
        idle = _played(emulator, idle[:offset] + fired[offset:offset + 1] + idle[offset + 1:], [0] * REST)
        lost.append(memory(idle) - memory(fired))
    took = np.diff(lost, axis=0, prepend=0)
    size = took.max(0)
    size[SPRITE_PAGE] = 0  # only a picture
    same = (size > 0) & ((took == 0) | (took == size)).all(0) & (memory(idle) == memory(state))
    hit = same & ((took == size).sum(0) > 1)
    return {int(b): int(size[b]) for b in np.flatnonzero(hit)}, np.flatnonzero(np.any(lost, axis=0) & ~same).tolist(), unfired


def _by_save(archive, health, rooms, skill, map_):
    """{save of the rooms where something has health: the damage of its share of TRIES tries with skill}. The same seeds for every skill."""
    saves = in_turns([saves if room in health else [] for room, saves in enumerate(rooms)])
    done = map_(functools.partial(damage, skill), [(archive.state(i), health[room], seed) for seed, (room, i) in zip(range(TRIES), itertools.cycle(saves))])
    total = collections.Counter()
    for (_, i), amount in zip(itertools.cycle(saves), done):
        total[i] += amount
    return total


def damage(skill, play):
    """What skill does in a try from play: (a state, {byte: what a hit takes, by weapon}, a seed). What one thing lost, in hits of the weapon
    that takes most, counts as its square: health must go in one try, as it comes back or she has to leave."""
    state, health, seed = play
    emulator, lost, gone = workers.emulator(), collections.Counter(), set()
    choices = pickable(PRESSES)
    steps, presses = explorers.drawn_try(np.random.default_rng(seed), np.full(choices, 1 / choices), explorers.Settings(skills=skill), way="skills")
    emulator.load(state)
    after = emulator.memory(state).copy()
    for _ in range(steps):
        emulator.run(PRESSES[presses.send(after)], FRAMES_PER_STEP)
        before, after = after, emulator.memory(emulator.save()).copy()
        for byte in health.keys() - gone:
            if lost[byte] and before[byte] <= max(health[byte]) and after[byte] != before[byte]:  # the last hit: the byte is free for something else
                lost[byte] += int(before[byte])
                gone.add(byte)
            elif (fell := int(before[byte]) - int(after[byte])) in health[byte]:
                lost[byte] += fell
    return sum((total / max(health[byte])) ** 2 for byte, total in lost.items())


def _played(emulator, state, steps):
    emulator.load(state)
    for press in steps:
        emulator.run(press, FRAMES_PER_STEP)
    return emulator.save()
