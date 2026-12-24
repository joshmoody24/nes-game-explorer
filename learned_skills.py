"""
How to spend a supply on purpose, learned from the archive's own saves: which few buttons make it fall, and which when. Tries at even odds
that spend it are cut down to the steps and buttons that were needed; what is left is tried in rooms it wasn't cut in, and the byte of memory
that says when to press which piece is looked for. Of that rule, and the same with fewer conditions or only its last press, the one is taken that does most damage (damage.py).
The answer is a text for skills.read. How often a piece was pressed counts for nothing.
"""
import collections
import functools
import itertools

import numpy as np

import damage
import game
from controls import FRAMES_PER_STEP, actions
from emulator import BUTTONS, TURBO
from places import room_of
from skills import INDEX, written
from supplies import even_odds

PRESSES = actions(True)
TRIES, STEPS = 800, 50  # a budget, as are the next two: less finds fewer pieces and says "too few" more often
CUT_FROM, TESTED_ON = 400, 400  # saves, room after room
PIECES = 14  # the commonest are tried elsewhere
LAG = 2  # steps left alone after a piece, for what it brings about to show
FEW = 5  # rooms: fewer that all say yes, a coin does too (damage.seldom_luck)


def learned(archive, byte, known, rng, map_):
    """(the text of the skill that spends the supply byte, "": none does, None: can't say yet; why). known: the skill learned before, one more candidate, or "".
    map_: as supplies.supply_test's.
    Pieces are cut in some rooms, when to press which is learned in others and has to gain in a third group too: a byte that only names a room says nothing
    about a new one."""
    rooms = saves_by_room(archive, rng)
    cut_from, *others = holders(archive, rooms, byte)
    if not cut_from or few_rooms(others):
        return None, f"too few rooms to say ({' and '.join(str(len({room for room, _ in saves})) for saves in (cut_from, *others))})"
    plays = lambda saves: [(state, even_odds(rng, STEPS)) for _, state in itertools.islice(itertools.cycle(saves), TRIES)]
    pieces = collections.Counter(map_(functools.partial(cut, byte), plays(cut_from)))
    if not +collections.Counter({piece: n for piece, n in pieces.items() if piece}):
        return "", f"none of {TRIES} tries spent it by a press"
    # A held skill is pressed again from where it left the game, so pieces are cut there too, and half the proof is there.
    commonest = next(piece for piece, _ in pieces.most_common() if piece)
    left = lambda saves: [(room, state) for (room, _), state in zip(saves, map_(functools.partial(left_by, byte, commonest), [state for _, state in saves])) if state]
    again = left(cut_from)
    pieces += collections.Counter(map_(functools.partial(cut, byte), plays(again)[:TRIES // 2])) if again else {}
    asked = sorted((piece for piece in pieces if piece), key=lambda piece: (-pieces[piece], len(piece)))[:PIECES]
    tried = [tried_from(saves + left(saves), byte, asked, map_) for saves in others]
    if few_rooms(tried):
        return None, f"too few rooms to say: {' and '.join(str(len({room for room, *_ in found})) for found in tried)} where buttons spent it"
    learn, check = (Tried(*map(np.array, zip(*found))) for found in tried)
    rule = when_to_press(learn, check, np.array([len(piece) for piece in asked]))
    # What comes before the last press often pays only from the very states saves were stored in, so each is tried without it where memory says when.
    shorter = [written([(None, asked[k]) if b is None else ((b, v), asked[k][-1:] if at_once else asked[k]) for b, v, k in rule[fewer:]])
               for at_once in (False, True) for fewer in range(len(rule))]
    candidates = [*dict.fromkeys([*shorter, known] if known else shorter)]
    text, said = damage.most_damage(archive, rooms, byte, candidates, rng, map_)
    spends = room_share(np.select([held(check, b, v) for b, v, _ in rule], [check.works[:, k] for *_, k in rule]), check.room)
    return text, f"{text or f'none taken, of {len(candidates)}: {candidates[0]}'} {said}; the longest spends it from {spends:.0%} of the saves of {len(set(check.room))} rooms where any did"


# Saves that pieces were tried from, one at a time: the room (a number), the memory, and by piece whether it spent the supply.
Tried = collections.namedtuple("Tried", "room memory works")


def tried_from(saves, byte, pieces, map_):
    """What a Tried is made of, for each of saves (room, state) that spent_by says something of."""
    found = map_(functools.partial(spent_by, byte, pieces), [state for _, state in saves])
    return [(room, *each) for (room, _), each in zip(saves, found) if each]


def few_rooms(groups):
    return any(len({room for room, *_ in saves}) < FEW for saves in groups)


def room_share(values, room):
    """The mean over the rooms of each room's mean: a room of many saves counts once."""
    return (np.bincount(room, values) / np.maximum(np.bincount(room), 1))[np.unique(room)].mean()


def held(tried, byte, value):
    """Which saves have value in byte (None: all)."""
    return np.ones(len(tried.memory), bool) if byte is None else tried.memory[:, byte] == value


def together(known):
    """One text for skills.read of {byte: the text of what spends it, "" or None}."""
    return ";".join(filter(None, known.values()))


def saves_by_room(archive, rng):
    """The live saves of each room, rooms and saves shuffled."""
    by_room = collections.defaultdict(list)
    for i in rng.permutation(np.flatnonzero(archive.active.view())).tolist():
        by_room[room_of(archive.places[i])].append(i)
    return list(by_room.values())


def holders(archive, by_room, byte):
    """[(room number, state)] of saves holding some of byte, from three groups of rooms, each room in its turn: half of the rooms, a quarter, a quarter."""
    import workers
    holds = lambda i: workers.emulator().view(archive.state(i))[byte] > 0
    rooms = [[(number, i) for i in saves] for number, saves in enumerate(by_room)]
    turns = [(save for turn in itertools.zip_longest(*group) for save in turn if save is not None) for group in (rooms[::2], rooms[1::4], rooms[3::4])]
    return [[(room, archive.state(i)) for room, i in itertools.islice((save for save in saves if holds(save[1])), most)]
            for saves, most in zip(turns, (CUT_FROM, TESTED_ON // 2, TESTED_ON // 2))]


def falls_at(byte, state, piece):
    """The step of piece, or of LAG steps after it, at which byte falls when it is pressed from state, but by a game over; or None."""
    import workers
    emulator = workers.emulator()
    emulator.load(state)
    held = emulator.view(state)[byte]
    for k, press in enumerate([*piece, *[0] * LAG], 1):
        emulator.run(press, FRAMES_PER_STEP)
        view = emulator.view(emulator.save())
        if game.current().game_over(view):
            return None
        if view[byte] < held:
            return k
        held = view[byte]
    return None


def cut(byte, play):
    """The fewest steps, and in them the fewest buttons, of a play (a state, its presses) that still spend byte; None: it didn't, or it falls by itself."""
    state, buttons = play
    piece = tuple(PRESSES[button] for button in buttons)
    spends = functools.partial(falls_at, byte, state)
    at = spends(piece)
    if at is None or spends((0,) * at) is not None:
        return None
    piece, size = piece[:at], at
    while size > 1 or len(piece) > 1:  # half of it goes, a quarter, ... one step, for as long as something goes
        size = max(1, min(size, len(piece)) // 2)
        shorter = next((rest for k in range(0, len(piece), size) if (rest := piece[:k] + piece[k + size:]) and spends(rest) is not None), None)
        if shorter:
            piece, size = shorter, 2 * size
        elif size == 1:
            break
    for k, bit in itertools.product(range(len(piece)), (TURBO, *(1 << b for b in BUTTONS.values()))):
        fewer = piece[:k] + (piece[k] & ~bit,) + piece[k + 1:]
        piece = fewer if piece[k] & bit and spends(fewer) is not None else piece
    return piece if all(press in INDEX and not press & TURBO for press in piece) else None


def left_by(byte, piece, state):
    """The state in which piece leaves the game, or None where it doesn't spend byte."""
    import workers
    return workers.emulator().save() if falls_at(byte, state, piece) is not None else None


def spent_by(byte, pieces, state):
    """(memory at a state, by piece whether it spends byte from there), or None where that says nothing: none is held, it falls by itself, or no piece spends it."""
    import workers
    memory = workers.emulator().memory(state)
    if not memory[byte] or falls_at(byte, state, (0,) * max(map(len, pieces))) is not None:
        return None
    works = [falls_at(byte, state, piece) is not None for piece in pieces]
    return (memory, works) if any(works) else None


def when_to_press(learn, check, lengths):
    """[(byte, value, piece number), ..., (None, None, the piece otherwise)]. Pieces are scored by how often they spend the supply for each step they take
    (lengths). Tests are added in front, the one that gains most on the saves learn, for as long as they also gain in more of check's rooms than luck would."""
    rates, checked = learn.works / lengths, check.works / lengths
    varies = np.flatnonzero((learn.memory != learn.memory[0]).any(0))
    seen, plain = learn.memory[:, varies], int(rates.mean(0).argmax())
    rule, now, now_checked = [(None, None, plain)], rates[:, plain], checked[:, plain]
    while True:
        gains = (rates - now[:, None]).astype(np.float32)
        best = max(((total.max(), value, *np.unravel_index(total.argmax(), total.shape)) for value in np.unique(seen)
                    for total in [(seen == value).T.astype(np.float32) @ gains]), default=(0,), key=lambda each: each[0])
        if best[0] <= 0:
            return rule
        _, value, column, piece = best
        byte = int(varies[column])
        gain = np.where(held(check, byte, value), checked[:, piece] - now_checked, 0)
        by_room = np.bincount(check.room, gain)
        if not damage.seldom_luck((by_room > 0).sum(), (by_room < 0).sum()):
            return rule
        rule, now, now_checked = [(byte, int(value), int(piece)), *rule], now + np.where(held(learn, byte, value), gains[:, piece], 0), now_checked + gain
