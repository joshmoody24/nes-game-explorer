"""
How to spend a supply on purpose, learned from the archive's own saves: which few buttons make it fall, and which when. Tries at even odds
that spend it are cut down to the steps and buttons that were needed; what is left is tried in rooms it wasn't cut in, and the byte of memory
that says when to press which piece is looked for. The answer is a text for skills.read. How often a piece was pressed counts for nothing, only
whether the supply falls.
"""
import collections
import functools
import itertools
import math

import numpy as np

import game
from controls import FRAMES_PER_STEP, actions, pickable
from emulator import BUTTONS, TURBO
from places import room_of
from skills import INDEX, written
from supplies import even_odds

PRESSES = actions(True)
TRIES, STEPS = 800, 50
CUT_FROM, TESTED_ON = 400, 400  # saves, room after room
PIECES = 14  # the commonest are tried elsewhere
LAG = 2  # steps left alone after a piece, for what it brings about to show
FEW = 30  # saves of other rooms: below it, too few to say
OFTEN, THAN_LUCK = 1 / 3, 3  # a skill must spend the supply from this share of them, and this many times as often as random buttons


def learned(archive, byte, rng, map_):
    """(the text of the skill that spends the supply byte, or "", why). map_: as supplies.supply_test's."""
    cut_from, others = holders(archive, byte, rng)
    if len(others) < FEW or not cut_from:
        return "", f"too few rooms to say ({len(cut_from)} and {len(others)} saves)"
    plays = lambda states: [(state, even_odds(rng, STEPS)) for state in itertools.islice(itertools.cycle(states), TRIES)]
    pieces = collections.Counter(map_(functools.partial(cut, byte), plays(cut_from)))
    if not +collections.Counter({piece: n for piece, n in pieces.items() if piece}):
        return "", f"none of {TRIES} tries spent it by a press"
    # A held skill is pressed again from where it left the game, so pieces are cut there too, and half the proof is there.
    commonest = next(piece for piece, _ in pieces.most_common() if piece)
    again = [state for state in map_(functools.partial(left_by, byte, commonest), cut_from) if state]
    pieces += collections.Counter(map_(functools.partial(cut, byte), plays(again)[:TRIES // 2])) if again else {}
    asked = sorted((piece for piece in pieces if piece), key=lambda piece: (-pieces[piece], len(piece)))[:PIECES]
    states = others + [state for state in map_(functools.partial(left_by, byte, commonest), others) if state]
    tried = [found for found in map_(functools.partial(spent_by, byte, asked), [(state, rng.integers(1 << 30)) for state in states]) if found]
    if len(tried) < FEW:
        return "", f"too few saves to say: {len(tried)} of other rooms where it doesn't fall by itself"
    memory, works = (np.array(column) for column in zip(*tried))
    luck, works = works[:, -1], works[:, :-1]
    order = rng.permutation(len(tried))
    rule = when_to_press(memory, works / [len(piece) for piece in asked], order[::2], order[1::2])
    pressed = np.select([memory[:, b] == v for b, v, _ in rule[:-1]], [works[:, k] for *_, k in rule[:-1]], works[:, rule[-1][2]]) if len(rule) > 1 else works[:, rule[0][2]]
    share, by_luck = pressed[order[1::2]].mean(), luck.mean()
    text = written([((b, v) if b is not None else None, asked[k]) for b, v, k in rule])
    said = f"{text} spends it from {share:.0%} of {len(tried) // 2} saves it wasn't learned from, random buttons from {by_luck:.0%}"
    return (text, said) if share >= OFTEN and share >= THAN_LUCK * by_luck else ("", f"not taken: {said}")


def together(known):
    """One text for skills.read of {byte: the text of what spends it, or ""}."""
    return ";".join(filter(None, known.values()))


def holders(archive, byte, rng):
    """States of live saves holding some of byte, from two halves of the rooms, each room in its turn."""
    live = rng.permutation(np.flatnonzero(archive.active.view())).tolist()
    by_room = collections.defaultdict(list)
    for i in live:
        by_room[room_of(archive.places[i])].append(i)
    import workers
    holds = lambda i: workers.emulator().view(archive.state(i))[byte] > 0
    rooms = list(by_room.values())  # in the order of a shuffled list: a random half
    turns = [(i for turn in itertools.zip_longest(*half) for i in turn if i is not None) for half in (rooms[::2], rooms[1::2])]
    return [[archive.state(i) for i in itertools.islice(filter(holds, saves), most)] for saves, most in zip(turns, (CUT_FROM, TESTED_ON))]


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


def spent_by(byte, pieces, asked):
    """(memory at a state, whether each piece spends byte from there, and whether random buttons do), or None where it falls by itself or none is held.
    asked: the state, a seed."""
    import workers
    state, seed = asked
    memory = workers.emulator().memory(state)
    if not memory[byte] or falls_at(byte, state, (0,) * max(map(len, pieces))) is not None:
        return None
    random = np.random.default_rng(seed).integers(pickable(PRESSES), size=len(pieces[0]))
    return memory, [falls_at(byte, state, piece) is not None for piece in (*pieces, [PRESSES[button] for button in random])]


def when_to_press(memory, rates, learn, check):
    """[(byte, value, piece number), ..., (None, None, the piece otherwise)]. rates: per save and piece, how often it spends the supply for each step it
    takes. Tests are added in front, the one that gains most on the saves learn, for as long as they also gain on the saves check beyond luck."""
    varies = np.flatnonzero((memory != memory[0]).any(0))
    seen = memory[:, varies]
    rule, now = [(None, None, int(rates[learn].mean(0).argmax()))], rates[:, rates[learn].mean(0).argmax()]
    while True:
        gains = (rates - now[:, None]).astype(np.float32)
        best = max(((total.max(), value, *np.unravel_index(total.argmax(), total.shape)) for value in np.unique(seen[learn])
                    for total in [(seen[learn] == value).T.astype(np.float32) @ gains[learn]]), default=(0,), key=lambda each: each[0])
        if best[0] <= 0:
            return rule
        _, value, column, piece = best
        gain = np.where(seen[:, column] == value, gains[:, piece], 0)
        better, worse = int((gain[check] > 0).sum()), int((gain[check] < 0).sum())
        if sum(math.comb(better + worse, k) for k in range(better, better + worse + 1)) / 2 ** (better + worse) >= 0.05:
            return rule
        rule, now = [(int(varies[column]), int(value), int(piece)), *rule], now + gain

