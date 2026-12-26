"""
Which spendable bytes are supplies worth hoarding (Josh, Dec 15), asked at the moments they fall. At most moments a supply
doesn't matter; just before a missile is fired, one button spends it and nothing else does, and just before a hit lands, play
with little energy sees less than the same play with much. Junk says neither, and on the hoard list it only splits saves that
should beat each other. The moments come from playing the buttons between two live saves again, and from tries at even button
odds: saves rarely press what their line never needed (SELECT, in lines without missiles). Judged from the save before, often
many steps early, missiles went unproven and Zelda's hearts were called junk (FINDINGS Dec 22).
"""
import functools
import itertools
from dataclasses import dataclass, field
from typing import NamedTuple

import numpy as np

import game
from controls import BUTTONS, FRAMES_PER_STEP, actions, pickable
from dice import Dice

PAIRS = 20_000  # live saves compared with the live save they came from, to find falls
TRIES = 600  # tries at even odds from random live saves, to find more
TRY_STEPS = 50
MOMENTS = 12  # a byte's moments asked, from each of the two
AFTER = 50  # steps played on from a moment
PRESSES = actions(True)
EVEN = pickable(actions(False))  # the buttons an even-odds try picks from: the first of PRESSES
QUESTIONS = (*(name for name in BUTTONS if name != "START"), "less of it")  # each button: does it alone spend it? And: does play go worse with less of it?
# What an answer says, as log odds of a supply against junk in thousandths (whole, so that their sums are the same in any language), from the shares measured on Metroid, Zelda and SMB (FINDINGS Dec 22): a
# button spends its supply at 9 moments in 10 or more, junk at a third at most; less of a supply is worse at half its
# moments or more and hardly ever better, less of junk is as often better.
ALONE = {True: 1003, False: -1902}  # ln(0.9 / 0.33), ln(0.1 / 0.67)
LESS_IS = {"worse": 1833, "better": -1386, "the same": -560}  # ln(0.5 / 0.08), ln(0.02 / 0.08), ln(0.48 / 0.84)
# A supply rarely rises, and what goes up and stays rarely falls: of the tries at even odds that moved one, about 1 in 20 moved
# it back. Junk (positions, flags, shots) goes both ways as readily. Kept saves can't tell: they hold more refills than play
# does (P3's missiles fell 1.9 times as often as they rose among kept saves, 178 times as often in tries; FINDINGS Dec 23).
ITS_WAY, BACK = 642, -2303  # ln(0.95 / 0.5), ln(0.05 / 0.5)
SURE = 6908  # ln(1000)
MOST = 3 * SURE  # what a byte's past counts at most, so that it can change its mind


class Moment(NamedTuple):
    state: bytes  # just before the byte fell
    buttons: bytes  # what was pressed from there on (indices into PRESSES)
    held: int


def moves(watched, play):
    """As play's buttons are pressed from its state: ({position in watched: the first Moment that byte fell}, the positions
    of those that rose, but by a game over, which gives everything back)."""
    import workers
    emulator = workers.emulator()
    state, buttons = play
    emulator.load(state)
    held, found, rose, over = emulator.view(state).take(watched), {}, set(), False
    for k, button in enumerate(buttons):
        emulator.run(PRESSES[button], FRAMES_PER_STEP)
        after = emulator.save()
        left = emulator.view(after).take(watched)
        for j in np.flatnonzero(left < held).tolist():
            found.setdefault(j, Moment(state, buttons[k:], int(held[j])))
        over = over or game.current().game_over(emulator.view(after))
        if not over:
            rose.update(np.flatnonzero(left > held).tolist())
        state, held = after, left
    return found, rose


def even_odds(dice, steps):
    """Buttons for a try at even odds, each held as briefly as a try ever holds them: the lowest repeat chance of explorers.explore."""
    profile = game.current()
    stay, buttons = profile.repeat_probability - profile.repeat_spread, [dice.below(EVEN)]
    while len(buttons) < steps:
        buttons.append(buttons[-1] if dice.chance(stay) else dice.below(EVEN))
    return bytes(buttons)


def moments(emulator, archive, listed, dice, map_):
    """For the bytes listed: ({byte: its Moments}, {byte: (the least of it, the most but for one save in 100) in the saves looked at},
    {byte: (how many tries it fell in, how many it rose in)})."""
    watched = np.array(listed)
    live = np.flatnonzero(archive.active.view()).tolist()
    with_parent = (i for i in dice.shuffled(live) if archive.parents[i] >= 0 and archive.states.live(archive.parents[i]))
    children, starts = list(itertools.islice(with_parent, PAIRS)), [dice.one_of(live) for _ in range(TRIES)]
    amounts = lambda saves: np.array([emulator.view(archive.state(i)).take(watched) for i in saves], np.uint8).reshape(-1, len(watched))
    left, held = amounts(children), amounts(archive.parents[i] for i in children)
    fell = [[children[k] for k in np.flatnonzero(column)[:MOMENTS]] for column in (left < held).T]
    replayed = sorted({i for saves in fell for i in saves})
    in_plays = functools.partial(map_, functools.partial(moves, watched))
    replays = dict(zip(replayed, in_plays([(archive.state(archive.parents[i]), archive.pressed_since_parent(i)) for i in replayed])))
    tries = list(in_plays([(archive.state(i), even_odds(dice, TRY_STEPS)) for i in starts]))
    seen = np.concatenate([left, held, amounts(starts)])
    return ({byte: [replays[i][0][j] for i in fell[j] if j in replays[i][0]] + [found[j] for found, _ in tries if j in found][:MOMENTS] for j, byte in enumerate(listed)},
            dict(zip(listed, zip(seen.min(0).tolist(), np.percentile(seen, 99, axis=0, method="nearest").tolist()))),
            {byte: (sum(j in found for found, _ in tries), sum(j in rose for _, rose in tries)) for j, byte in enumerate(listed)})


def answers(settings, asked):
    """The log odds one Moment of a byte gives each of QUESTIONS. asked: (the byte, its place in a state, the least and the most of it, the Moment, a seed)."""
    import workers
    emulator = workers.emulator()
    byte, offset, least, most, moment, seed = asked

    def spends(action):
        emulator.load(moment.state)
        emulator.run(action, FRAMES_PER_STEP)
        return int(emulator.memory()[byte]) < moment.held
    spent = {action: spends(action) for action in PRESSES[:EVEN]}

    def alone(button):
        pressed, unpressed = ([s for action, s in spent.items() if bool(action >> BUTTONS[button] & 1) == on] for on in (True, False))
        return 2 * sum(pressed) >= len(pressed) and not any(unpressed)
    buttons = moment.buttons[:AFTER] + even_odds(Dice(seed), AFTER)
    poor, rich = (reach(emulator, settings, moment.state[:offset] + bytes([amount]) + moment.state[offset + 1:], buttons)
                  for amount in (least, max(most, moment.held)))
    return [*(ALONE[bool(alone(button))] for button in QUESTIONS[:-1]), LESS_IS["worse" if poor < rich else "better" if poor > rich else "the same"]]


def reach(emulator, settings, state, buttons):
    """How far pressing buttons gets: (whether the game still listens at the end, how many places it saw). Dying is neither."""
    from listening import frozen
    from nes import BLOCK
    from reckoning import moved
    profile = game.current()
    emulator.load(state)
    scroll = position = emulator.scroll(state)
    places = set()
    for button in buttons:
        emulator.run(PRESSES[button], FRAMES_PER_STEP)
        state = emulator.save()
        memory, previous, scroll = emulator.view(state), scroll, emulator.scroll(state)
        if profile.game_over(memory):
            return False, -1
        position = moved(position, previous, scroll, BLOCK)
        places.add(profile.place(position, scroll, memory, settings))
    return not frozen(emulator, state), len(places)


@dataclass
class Evidence:
    """What was answered so far about each key (a spendable byte), summed: proven once one question's yeses put it beyond
    doubt, junk once every question's noes do, and until then it can't tell, which keeps the key. Asked again when the archive has made
    twice the saves."""
    questions: tuple = QUESTIONS
    odds: dict = field(default_factory=dict)  # key -> the log odds each question gives
    made: dict = field(default_factory=dict)  # key -> saves made when last asked

    def __post_init__(self):
        self.odds = {key: in_thousandths(odds) for key, odds in self.odds.items()}

    def judge(self, made, candidates, test):
        """(the candidates that are junk, those asked this time, lines saying what was judged). test: keys -> {key: its answers, each a row of log odds by question}."""
        due = sorted(key for key in set(candidates) if made >= 2 * self.made.get(key, 0))
        said = []
        for key, answered in (test(due) if due else {}).items():
            self.odds[key] = np.clip(self.odds.get(key, 0) + np.reshape(answered, (-1, len(self.questions))).sum(0), -MOST, MOST)
            self.made[key] = made
            best = int(np.argmax(self.odds[key]))
            said.append(f"{key}: {self.verdict(key)} ({self.questions[best]}: {self.odds[key][best] / 1000:+.0f}; {len(answered)} answers), judged again at {2 * made} saves made")
        return self.junk() & set(candidates), set(due), said

    def verdict(self, key):
        best = np.max(self.odds.get(key, 0))
        return "proven" if best >= SURE else "junk" if best <= -SURE else "can't tell"

    def junk(self):
        return {key for key in self.odds if self.verdict(key) == "junk"}

    def proven(self):
        return {key for key in self.odds if self.verdict(key) == "proven"}


def in_thousandths(odds):
    """odds as Evidence sums them. Runs until Dec 26 stored them as floats."""
    return np.floor(odds * 1000 + 0.5).astype(np.int64) if odds.dtype.kind == "f" else odds


def against_one_way(its_way, back):
    """The log odds, never for it, that a byte goes one way as a supply goes down: tries that moved it its way, and back."""
    return min(0, its_way * ITS_WAY + back * BACK)


def supply_test(emulator, settings, archive, dice, map_, must_fall=(), one_way=()):
    """Evidence.judge's test of spendable bytes, on the archive as it is. map_ runs its presses and tries: a pool's map spreads them
    over its processes, with the same result. A byte that tries move the wrong way too readily answers no to every question: up, for one of
    must_fall (nothing but trying it says it is a supply); both ways, for one of one_way (its counts say it goes up and stays, as
    Zelda's pause flag and Metroid's timer do when kept saves have mostly seen them set)."""
    def test(listed):
        found, amounts, moved = moments(emulator, archive, listed, dice, map_)
        against = {byte: against_one_way(fell, rose) if byte in must_fall
                   else max(against_one_way(fell, rose), against_one_way(rose, fell)) if byte in one_way else 0 for byte, (fell, rose) in moved.items()}
        said = {byte: [[no] * len(QUESTIONS)] if no else [] for byte, no in against.items()}
        asked = [(byte, int(emulator.state_offsets([byte])[0]), *amounts[byte], moment, k) for byte in listed if against[byte] > -SURE
                 for k, moment in enumerate(found[byte])]
        for (byte, *_), answer in zip(asked, map_(functools.partial(answers, settings), asked)):
            said[byte].append(answer)
        return said
    return test
