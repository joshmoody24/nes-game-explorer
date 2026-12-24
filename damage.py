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
    rooms: a list of saves each. map_: as supplies.supply_test's. The candidate is chosen on all saves. It is taken if what is best on one half of them
    leads no skill on the other, as what luck chose doesn't; none is if even the one chosen does less. A line of play speaks once, by its last armed save."""
    offset = int(workers.emulator().state_offsets([byte])[0])
    last = set(archive.ends_of_lines([i for saves in rooms for i in saves if archive.state(i)[offset] >= SHOTS]))
    armed = {room: [i for i in saves if i in last] for room, saves in enumerate(rooms)}
    pieces = [*dict.fromkeys(steps for text in candidates for _, steps in skills.read(text)[0])]
    health = with_health(archive, armed, byte, offset, pieces, rng, map_)
    if not health:
        return None, "nothing it damages was found"
    halves = [{room: armed[room][half::2] for room in health} for half in (0, 1)]
    does = {skill: [_by_save(archive, health, half, skill, map_) for half in halves] for skill in (NO_SKILL, *candidates)}
    mean = lambda skill, on: np.mean([amount for half in on for amount in does[skill][half].values()])
    best = lambda *on: max(candidates, key=lambda skill: mean(skill, on))
    leads = lambda chosen: collections.Counter(np.sign(amount - does[NO_SKILL][half][i]) for half in (0, 1) for i, amount in does[chosen(half)][half].items())
    text, unseen, seen = best(0, 1), leads(lambda half: best(1 - half)), leads(lambda half: best(0, 1))
    said = (f"does {mean(text, (0, 1)):.2f} of damage a try, no skill {mean(NO_SKILL, (0, 1)):.2f}, in {len(health)} rooms where something has health (bytes "
            f"{', '.join(map(str, sorted({b for known in health.values() for b in known})))}); more than no skill from {unseen[1]} saves, less from {unseen[-1]}")
    return text if seldom_luck(unseen[1], unseen[-1]) else NO_SKILL if seldom_luck(seen[-1], seen[1]) else None, said


def seldom_luck(better, worse):
    """Whether as many coins fall this way at most one time in 20."""
    return sum(math.comb(better + worse, k) for k in range(better, better + worse + 1)) / 2 ** (better + worse) < 0.05


def in_turns(rooms):
    """(room, save) without end, of {room: its saves}: a save of each room, then the next of each, and round again."""
    turns = [(room, itertools.cycle(saves)) for room, saves in rooms.items() if saves]
    while turns:
        for room, saves in turns:
            yield room, next(saves)


def with_health(archive, rooms, byte, offset, pieces, rng, map_):
    """{room where something has health: {byte: what a hit takes, by weapon}}. rooms: {room: its saves that can fire}. pieces: what may spend the supply byte.
    offset: its place in a state."""
    def look(rooms):
        saves = [*itertools.islice(in_turns(rooms), SHOT_FROM)]
        seeds = rng.integers(2 ** 32, size=len(saves)).tolist()
        return [*zip(saves, map_(functools.partial(on_a_walk, byte, offset, pieces), ((archive.state(i), seed) for (_, i), seed in zip(saves, seeds))))]
    seen = look(rooms)
    where = {room for (room, _), (hits, *_) in seen if hits}
    return healths(seen + look({room: rooms[room] for room in sorted(where)}))


def healths(seen):
    """{room: {byte: what shots take of it, by weapon}} from [((room, save), what shot said)]. Each save speaks once for each fall (a byte, how much): for
    health where shots brought it about more often than not. Saves of one room have to speak for it more often, beyond luck, than any speak against it: in a
    room where walking always hurts, only the others show that where she stands falls anyway. A smaller fall is another: a beam hurts, and spends nothing."""
    took = collections.defaultdict(set)
    for (room, _), (hits, *_) in seen:
        for byte, size in hits:
            took[room, byte].add(size)
    falls = {(byte, size) for (_, byte), sizes in took.items() for size in sizes}
    spoken = collections.Counter()
    for (room, i), (hits, changed, unfired) in seen:
        spoken.update((room, i, fall) for fall in hits)
        spoken.subtract((room, i, fall) for fall in falls.intersection(unfired) | {(byte, size) for byte in changed for size in took.get((room, byte), ())})
    better = collections.Counter((room, fall) for (room, _, fall), votes in spoken.items() if votes > 0)
    worse = collections.Counter(fall for (*_, fall), votes in spoken.items() if votes < 0)
    health = collections.defaultdict(dict)
    for (room, (byte, size)), saves in better.items():
        if seldom_luck(saves, worse[byte, size]):
            health[room].setdefault(byte, set()).add(size)
    return dict(health)


def on_a_walk(byte, offset, pieces, play):
    """What shot says from where some presses at even odds lead (play: a state, a seed), pieces in random order: one spot, or one piece, may miss everywhere."""
    state, seed = play
    rng = np.random.default_rng(seed)
    steps = int(rng.integers(1, explorers.Settings().steps_per_segment))
    there = _played(workers.emulator(), state, [PRESSES[button] for button in even_odds(rng, steps)])
    return shot(byte, offset, [pieces[k] for k in rng.permutation(len(pieces))], there)


def shot(byte, offset, pieces, state):
    """What SHOTS shots from a state say, each by the first of pieces that spends the supply byte there: ([(byte, how much each shot that hit took)], the bytes
    that changed otherwise, [(byte, how much it fell)] in presses that spent nothing). offset: the supply's place in a state."""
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
            return [], [], unfired
        fired = after
        idle = _played(emulator, idle, [press & ~piece[-1] for press in piece])
        idle = _played(emulator, idle[:offset] + fired[offset:offset + 1] + idle[offset + 1:], [0] * REST)
        lost.append(memory(idle) - memory(fired))
    took = np.diff(lost, axis=0, prepend=0)
    size = took.max(0)
    size[SPRITE_PAGE] = 0  # only a picture
    same = (size > 0) & ((took == 0) | (took == size)).all(0) & (memory(idle) == memory(state))
    hit = same & ((took == size).sum(0) > 1)
    return [(int(b), int(size[b])) for b in np.flatnonzero(hit)], np.flatnonzero(np.any(lost, axis=0) & ~same).tolist(), unfired


def _by_save(archive, health, rooms, skill, map_):
    """{save of rooms, where something has health: the damage of its share of half of TRIES tries with skill}. The same seeds for every skill."""
    saves = [*itertools.islice(in_turns(rooms), TRIES // 2)]
    total = collections.Counter()
    for (_, i), done in zip(saves, map_(functools.partial(damage, skill), [(archive.state(i), health[room], seed) for seed, (room, i) in enumerate(saves)])):
        total[i] += done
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
