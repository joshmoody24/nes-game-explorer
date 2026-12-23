"""
Which spendable bytes are supplies worth hoarding (Josh, Dec 15), asked at the moments they fall. At most moments a supply
doesn't matter; just before a missile is fired, one button spends it and nothing else does, and just before a hit lands, play
with little energy sees less than the same play with much. Junk says neither, and on the hoard list it only splits saves that
should beat each other. The moments come from playing the buttons between two live saves again, and from tries at even button
odds: saves rarely press what their line never needed (SELECT, in lines without missiles). Judged from the save before, often
many steps early, missiles went unproven and Zelda's hearts were called junk (FINDINGS Dec 22).

Which item entries are gear (--gear-items, Josh, Dec 18): an item bit whose clearing changes nothing in paired tries is
bookkeeping (a pickup-history list), and in item sets it only makes known places new again (FINDINGS "Cross race").
"""
import functools
import itertools
from dataclasses import dataclass, field
from typing import NamedTuple

import numpy as np

import game
import hoard
from controls import FRAMES_PER_STEP, actions, pickable
from emulator import BUTTONS

PAIRS = 20_000  # live saves compared with the live save they came from, to find falls
TRIES = 600  # tries at even odds from random live saves, to find more
TRY_STEPS = 50
MOMENTS = 12  # a byte's moments asked, from each of the two
AFTER = 50  # steps played on from a moment
PRESSES = actions(True)
EVEN = pickable(actions(False))  # the buttons an even-odds try picks from: the first of PRESSES
QUESTIONS = (*(name for name in BUTTONS if name != "START"), "less of it")  # each button: does it alone spend it? And: does play go worse with less of it?
# What an answer says, as log odds of a supply against junk, from the shares measured on Metroid, Zelda and SMB (FINDINGS Dec 22): a
# button spends its supply at 9 moments in 10 or more, junk at a third at most; less of a supply is worse at half its
# moments or more and hardly ever better, less of junk is as often better.
ALONE = {True: np.log(0.9 / 0.33), False: np.log(0.1 / 0.67)}
LESS_IS = {"worse": np.log(0.5 / 0.08), "better": np.log(0.02 / 0.08), "the same": np.log(0.48 / 0.84)}
# A supply rarely rises, and what goes up and stays rarely falls: of the tries at even odds that moved one, about 1 in 20 moved
# it back. Junk (positions, flags, shots) goes both ways as readily. Kept saves can't tell: they hold more refills than play
# does (P3's missiles fell 1.9 times as often as they rose among kept saves, 178 times as often in tries; FINDINGS Dec 23).
ITS_WAY, BACK = np.log(0.95 / 0.5), np.log(0.05 / 0.5)
SURE = np.log(1000)
MOST = 3 * SURE  # what a byte's past counts at most, so that it can change its mind

SITES = 30  # live saves holding an item entry that gear_test tries from
MIN_SITES = 15  # ... and how many must hold it to be judged
TRIES_EACH = 4  # tries per save with the same buttons from it and from it with the entry cleared
# Saves tries from which end differently with an item entry cleared, for it to be gear (gear_test). Of 30 Metroid saves
# (Dec 18): bombs 5, the long beam 4, the morph ball 8, the tank counter 3; each of 40 pickup-history bits 0.
CHANGED_SITES = 2
GEAR_QUESTIONS = ("clearing it changes how tries end",)
GEAR = {True: 2 * MOST, False: -2.5 * SURE}  # one yes makes gear whatever came before; an entry held for gear is junk after two noes in a row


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


def even_odds(rng, steps):
    """Buttons for a try at even odds, each held as long as plain tries hold theirs (explorers.explore)."""
    profile = game.current()
    new = rng.random(steps) > profile.repeat_probability - profile.repeat_spread
    new[0] = True
    return bytes(rng.integers(EVEN, size=steps)[np.maximum.accumulate(np.where(new, np.arange(steps), 0))].tolist())


def moments(emulator, archive, listed, rng, map_):
    """For the bytes listed: ({byte: its Moments}, {byte: (the least of it, the most but for one save in 100) in the saves looked at},
    {byte: (how many tries it fell in, how many it rose in)})."""
    watched = np.array(listed)
    live = np.flatnonzero(archive.active.view())
    with_parent = (int(i) for i in rng.permutation(live) if archive.parents[i] >= 0 and archive.states.live(archive.parents[i]))
    children, starts = list(itertools.islice(with_parent, PAIRS)), rng.choice(live, TRIES)
    amounts = lambda saves: np.array([emulator.view(archive.state(i)).take(watched) for i in saves], np.uint8).reshape(-1, len(watched))
    left, held = amounts(children), amounts(archive.parents[i] for i in children)
    fell = [[children[k] for k in np.flatnonzero(column)[:MOMENTS]] for column in (left < held).T]
    replayed = sorted({i for saves in fell for i in saves})
    in_plays = functools.partial(map_, functools.partial(moves, watched))
    replays = dict(zip(replayed, in_plays([(archive.state(archive.parents[i]), archive.pressed_since_parent(i)) for i in replayed])))
    tries = list(in_plays([(archive.state(i), even_odds(rng, TRY_STEPS)) for i in starts]))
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
        return np.mean(pressed) >= 0.5 and not any(unpressed)
    buttons = moment.buttons[:AFTER] + even_odds(np.random.default_rng(seed), AFTER)
    poor, rich = (reach(emulator, settings, moment.state[:offset] + bytes([amount]) + moment.state[offset + 1:], buttons)
                  for amount in (least, max(most, moment.held)))
    return [*(ALONE[bool(alone(button))] for button in QUESTIONS[:-1]), LESS_IS["worse" if poor < rich else "better" if poor > rich else "the same"]]


def reach(emulator, settings, state, buttons):
    """How far pressing buttons gets: (whether the game still listens at the end, how many places it saw). Dying is neither."""
    from explorers import frozen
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
    """What was answered so far about each key (a spendable byte, an item entry), summed: proven once one question's yeses put it beyond
    doubt, junk once every question's noes do, and until then it can't tell, which keeps the key. Asked again when the archive has made
    twice the saves."""
    questions: tuple = QUESTIONS
    odds: dict = field(default_factory=dict)  # key -> the log odds each question gives
    made: dict = field(default_factory=dict)  # key -> saves made when last asked

    def judge(self, made, candidates, test):
        """(the candidates that are junk, lines saying what was judged). test: keys -> {key: its answers, each a row of log odds by question}."""
        due = sorted(key for key in set(candidates) if made >= 2 * self.made.get(key, 0))
        said = []
        for key, answered in (test(due) if due else {}).items():
            self.odds[key] = np.clip(self.odds.get(key, 0) + np.reshape(answered, (-1, len(self.questions))).sum(0), -MOST, MOST)
            self.made[key] = made
            best = int(np.argmax(self.odds[key]))
            said.append(f"{key}: {self.verdict(key)} ({self.questions[best]}: {self.odds[key][best]:+.0f}; {len(answered)} answers), judged again at {2 * made} saves made")
        return self.junk() & set(candidates), said

    def verdict(self, key):
        best = np.max(self.odds.get(key, 0))
        return "proven" if best >= SURE else "junk" if best <= -SURE else "can't tell"

    def junk(self):
        return {key for key in self.odds if self.verdict(key) == "junk"}

    def proven(self):
        return {key for key in self.odds if self.verdict(key) == "proven"}


def against_one_way(its_way, back):
    """The log odds, never for it, that a byte goes one way as a supply goes down: tries that moved it its way, and back."""
    return min(0, its_way * ITS_WAY + back * BACK)


def supply_test(emulator, settings, archive, rng, map_, must_prove=None):
    """Evidence.judge's test of spendable bytes, on the archive as it is. map_ runs its presses and tries (paired_outcomes).
    must_prove (--proven-stays; None: off): of these, one that tries raise too readily for a supply answers no to every question.
    Of the others, kept for going up and staying, one that tries move too readily both ways (Zelda's pause flag)."""
    def test(listed):
        found, amounts, moved = moments(emulator, archive, listed, rng, map_)
        against = {byte: 0 if must_prove is None else against_one_way(fell, rose) if byte in must_prove
                   else max(against_one_way(fell, rose), against_one_way(rose, fell)) for byte, (fell, rose) in moved.items()}
        said = {byte: [[no] * len(QUESTIONS)] if no else [] for byte, no in against.items()}
        asked = [(byte, int(emulator.state_offsets([byte])[0]), *amounts[byte], moment, k) for byte in listed if against[byte] > -SURE
                 for k, moment in enumerate(found[byte])]
        for (byte, *_), answer in zip(asked, map_(functools.partial(answers, settings), asked)):
            said[byte].append(answer)
        return said
    return test


def changes_play(emulator, settings, sites, entry, map_):
    """True when, from at least CHANGED_SITES of the saves, tries end differently (other places kept, or a death) with
    the entry cleared."""
    outcomes = paired_outcomes(emulator, settings, sites, entry, map_)
    return len({k // TRIES_EACH for k, (held, without) in enumerate(outcomes) if held != without}) >= CHANGED_SITES


def paired_outcomes(emulator, settings, sites, entry, map_):
    """TRIES_EACH (outcome held, outcome with the entry cleared) per site. map_ runs them: a process pool's map spreads them
    over its processes, with the same result."""
    offset = emulator.state_offsets([hoard.byte(entry)])[0]
    pairs = [(state, cleared(state, offset, hoard.mask(entry)), seed) for state in sites for seed in range(TRIES_EACH)]
    return list(map_(functools.partial(paired_outcome, settings), pairs))


def cleared(state, offset, bits):
    changed = bytearray(state)
    changed[offset] &= ~bits & 0xFF
    return bytes(changed)


def paired_outcome(settings, pair):
    """The outcome of a try from a save and of the same try (same seed) from it with an entry cleared, on this process's
    emulator (workers.emulator)."""
    import explorers
    import workers
    from shared_places import Known
    emulator = workers.emulator()
    state, without, seed = pair
    return tuple(outcome(alone(explorers, lambda: explorers.explore(
        emulator, np.random.default_rng(seed), settings, Known(), 0, s, 0, explorers.place_of_state(emulator, s, settings),
        emulator.scroll(s), pickups=explorers.PickupsUnread))) for s in (state, without))


def alone(explorers, try_):
    """A probe try with fresh worker-globals, put back after: no try changes what the run's or the next probe's sees
    (code review Dec 16: swapped once per byte, the held try of each pair leaked into the zeroed one)."""
    kept = explorers._seen, explorers._waits_end
    try:
        explorers._seen, explorers._waits_end = None, set()
        return try_()
    finally:
        explorers._seen, explorers._waits_end = kept


class Outcome(NamedTuple):
    places: frozenset  # where the try kept visits
    died: bool


def outcome(segment):
    return Outcome(frozenset(place for place, _ in segment.candidates), segment.died)


def holders(archive):
    """{item entry: the live saves holding it, ascending} under the archive's hoard list."""
    by_held = {}  # by the tuple's id: saves mostly share one (hoard.shared), and hashing ~100 numbers per save is slow
    for i in np.flatnonzero(archive.active.view()).tolist():
        by_held.setdefault(id(archive.holdings[i]), (archive.holdings[i], []))[1].append(i)
    found = {}
    for k, entry in enumerate(hoard.entries(archive.hoard_list)):
        if "&" in entry:
            saves = sorted(i for held, at in by_held.values() if held[k] for i in at)
            if saves:
                found[entry] = saves
    return found


def gear_candidates(held_by):
    """The item entries (holders) enough live saves hold for gear_test to judge. One held by fewer stays in item sets
    until it can be judged: wrongly left out, a new item loses its holders' first sightings for good; wrongly kept, a
    pickup-history bit splits places only until then."""
    return sorted(entry for entry, saves in held_by.items() if len(saves) >= MIN_SITES)


def gear_test(emulator, settings, archive, held_by, rng, map_):
    """Evidence.judge's test of item entries (gear_candidates): gear when clearing it in saves holding it changes how tries
    from them end (changes_play)."""
    def test(entries):
        return {entry: [[GEAR[changes_play(emulator, settings, [archive.state(i) for i in rng.permutation(held_by[entry])[:SITES]], entry, map_)]]]
                for entry in entries}
    return test
