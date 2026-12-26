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
from controls import BUTTONS, FRAMES_PER_STEP, actions, pickable
from dice import Dice
from emulator import TURBO
from places import room_of
from skills import INDEX, written
from supplies import even_odds

PRESSES = actions(True)
TRIES, STEPS = 800, 50  # a budget, as are the next two: less finds fewer pieces and says "too few" more often
CUT_FROM, TESTED_ON = 400, 400  # saves, room after room
PIECES = 14  # the commonest are tried elsewhere
LAG = 2  # steps left alone after a piece, for what it brings about to show
EACH_STEP = math.lcm(*range(1, 17))  # what a press that works is worth, shared among its steps: whole, so sums don't hang on their order
FEW = 5  # rooms: fewer that all say yes, a coin does too (seldom_luck)
# Where the supply can be spent at all, a skill must do it more often than not, and THAN_LUCK times as often as random buttons.
# Seen: missiles 84-94%, 3.3 to 5 times as often; energy (by walking into something) passed one bar or the other (65% against 31%, 19% against 2%), never both.
OFTEN, THAN_LUCK = 1 / 2, 3


def learned(archive, byte, dice, map_):
    """(the text of the skill that spends the supply byte, "": none does, None: can't say yet; why). map_: as supplies.supply_test's.
    Pieces are cut in some rooms, when to press which is learned in others and has to gain in a third group too: a byte that only names a room says nothing
    about a new one."""
    cut_from, *others = holders(archive, byte, dice)
    if not cut_from or few_rooms(others):
        return None, f"too few rooms to say ({' and '.join(str(len({room for room, _ in saves})) for saves in (cut_from, *others))})"
    plays = lambda saves: [(state, even_odds(dice, STEPS)) for _, state in itertools.islice(itertools.cycle(saves), TRIES)]
    pieces = collections.Counter(map_(functools.partial(cut, byte), plays(cut_from)))
    if not +collections.Counter({piece: n for piece, n in pieces.items() if piece}):
        return "", f"none of {TRIES} tries spent it by a press"
    # A held skill is pressed again from where it left the game, so pieces are cut there too, and half the proof is there.
    commonest = next(piece for piece, _ in pieces.most_common() if piece)
    left = lambda saves: [(room, state) for (room, _), state in zip(saves, map_(functools.partial(left_by, byte, commonest), [state for _, state in saves])) if state]
    again = left(cut_from)
    pieces += collections.Counter(map_(functools.partial(cut, byte), plays(again)[:TRIES // 2])) if again else {}
    asked = sorted((piece for piece in pieces if piece), key=lambda piece: (-pieces[piece], len(piece)))[:PIECES]
    tried = [tried_from(saves + left(saves), byte, asked, dice, map_) for saves in others]
    if few_rooms(tried):
        return None, f"too few rooms to say: {' and '.join(str(len({room for room, *_ in found})) for found in tried)} where buttons spent it"
    learn, check = (Tried(*map(np.array, zip(*found))) for found in tried)
    rule = when_to_press(learn, check, np.array([len(piece) for piece in asked]))
    by_rule = lambda column: np.select([held(check, b, v) for b, v, _ in rule], [column[:, k] for *_, k in rule])
    share, by_luck = room_share(by_rule(check.works), check.room), room_share(by_rule(check.luck), check.room)
    text = written([((b, v) if b is not None else None, asked[k]) for b, v, k in rule])
    said = f"{text} spends it from {share:.0%} of the saves of {len(set(check.room))} other rooms where any buttons did, random ones from {by_luck:.0%}"
    return (text, said) if share >= OFTEN and share >= THAN_LUCK * by_luck else ("", f"not taken: {said}")


# Saves that pieces were tried from, one at a time: the room (a number), the memory, and by piece whether it spent the supply and whether as many random buttons did.
Tried = collections.namedtuple("Tried", "room memory works luck")


def tried_from(saves, byte, pieces, dice, map_):
    """What a Tried is made of, for each of saves (room, state) that spent_by says something of."""
    found = map_(functools.partial(spent_by, byte, pieces), [(state, dice.below(1 << 30)) for _, state in saves])
    return [(room, *each) for (room, _), each in zip(saves, found) if each]


def few_rooms(groups):
    return any(len({room for room, *_ in saves}) < FEW for saves in groups)


def room_share(values, room):
    """The mean over the rooms of each room's share of the values that are 1: a room of many saves counts once. Summed in whole millionths: a sum of floats hangs on its order."""
    rooms = np.unique(room)
    shares = 10 ** 6 * np.bincount(room, values).astype(int)[rooms] // np.bincount(room)[rooms]
    return int(shares.sum()) // len(rooms) / 10 ** 6


def held(tried, byte, value):
    """Which saves have value in byte (None: all)."""
    return np.ones(len(tried.memory), bool) if byte is None else tried.memory[:, byte] == value


def seldom_luck(better, worse):
    """Whether as many coins fall this way at most one time in 20."""
    return sum(math.comb(better + worse, k) for k in range(better, better + worse + 1)) / 2 ** (better + worse) < 0.05


def together(known):
    """One text for skills.read of {byte: the text of what spends it, "" or None}."""
    return ";".join(filter(None, known.values()))


def holders(archive, byte, dice):
    """[(room number, state)] of live saves holding some of byte, from three groups of rooms, each room in its turn: half of the rooms, a quarter, a quarter."""
    live = dice.shuffled(np.flatnonzero(archive.active.view()).tolist())
    by_room = collections.defaultdict(list)
    for i in live:
        by_room[room_of(archive.places[i])].append(i)
    import workers
    holds = lambda i: workers.emulator().view(archive.state(i))[byte] > 0
    rooms = [[(number, i) for i in saves] for number, saves in enumerate(by_room.values())]  # in the order of a shuffled list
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


def spent_by(byte, pieces, asked):
    """(memory at a state, by piece whether it spends byte from there, by piece whether as many random buttons do), or None where that says nothing: none is held,
    it falls by itself, or no buttons tried spend it. asked: the state, a seed."""
    import workers
    state, seed = asked
    memory = workers.emulator().memory(state)
    if not memory[byte] or falls_at(byte, state, (0,) * max(map(len, pieces))) is not None:
        return None
    dice = Dice(seed)
    spends = lambda piece: falls_at(byte, state, piece) is not None
    works = [spends(piece) for piece in pieces]
    luck = [spends([PRESSES[dice.below(pickable(PRESSES))] for _ in piece]) for piece in pieces]
    return (memory, works, luck) if any(works + luck) else None


def when_to_press(learn, check, lengths):
    """[(byte, value, piece number), ..., (None, None, the piece otherwise)]. Pieces are scored by how often they spend the supply for each step they take
    (lengths). Tests are added in front, the one that gains most on the saves learn, for as long as they also gain in more of check's rooms than luck would."""
    rates, checked = (tried.works * (EACH_STEP // lengths) for tried in (learn, check))
    varies = np.flatnonzero((learn.memory != learn.memory[0]).any(0))
    seen, plain = learn.memory[:, varies], int(rates.sum(0).argmax())
    rule, now, now_checked = [(None, None, plain)], rates[:, plain], checked[:, plain]
    while True:
        gains = (rates - now[:, None]).astype(float)  # far below 2^53, so exact; numpy multiplies floats much sooner
        best = max(((total.max(), value, *np.unravel_index(total.argmax(), total.shape)) for value in np.unique(seen)
                    for total in [(seen == value).T.astype(float) @ gains]), default=(0,), key=lambda each: each[0])
        if best[0] <= 0:
            return rule
        _, value, column, piece = best
        byte = int(varies[column])
        gain = np.where(held(check, byte, value), checked[:, piece] - now_checked, 0)
        by_room = np.bincount(check.room, gain)
        if not seldom_luck((by_room > 0).sum(), (by_room < 0).sum()):
            return rule
        rule, now, now_checked = [(byte, int(value), int(piece)), *rule], now + np.where(held(learn, byte, value), gains[:, piece], 0), now_checked + gain
