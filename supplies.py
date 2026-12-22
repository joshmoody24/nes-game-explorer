"""
Which spendable bytes are supplies worth hoarding (Josh, Dec 15). Two kinds, either is enough:
a button spends it directly (missiles: fire, and it drops; no press, no drop), or zeroing it costs screens or lives
(energy). Junk the spend test lets through, like an enemy's countdown or a clock, passes neither, and on the hoard
list it only splits saves that should beat each other. Tested on R4's saves before building (FINDINGS, Dec 15).

Which item entries are gear (--gear-items, Josh, Dec 18), by the same paired tries: an item bit whose clearing changes
nothing is bookkeeping (a pickup-history list), and in item sets it only makes known places new again (FINDINGS "Cross
race"). Both judges' verdicts follow one rule (Verdicts).
"""

import functools
from collections import deque
from dataclasses import dataclass, field
from typing import NamedTuple

import numpy as np
from scipy.stats import binomtest, fisher_exact

import hoard
from controls import ACTIONS, FRAMES_PER_STEP, pickable

SITES = 30  # saves just before the byte fell, per test
EXAMINED = 4000  # saves looked at to find them
PRESS_STEPS = 2
MIN_SITES = 15  # spend sites per button sample, below which it can't tell
MIN_REACTING = 5  # sites where some presses spend it and others don't, for a button to be judged one that spends it
PRESSED_SPENDS = 0.5  # the button spends it at least this often...
UNPRESSED_SPENDS = 0.05  # ...and without it, about never (769: 0.71 vs 0.19 fails; missiles: 0.85 vs 0.00 pass)
PAIRS = 4  # tries per site with the same buttons from the save and from it with the byte at 0
SURE = 0.01
# Saves tries from which end differently with an item entry cleared, for it to be gear (gear_test). Of 30 Metroid saves
# (Dec 18): bombs 5, the long beam 4, the morph ball 8, the tank counter 3; each of 40 pickup-history bits 0.
CHANGED_SITES = 2


def spend_sites(emulator, archive, byte, rng, wanted=SITES):
    """Up to wanted live saves whose live child holds less of byte: where it was spent."""
    sites = []
    for child in rng.permutation(np.flatnonzero(archive.active.view()))[:EXAMINED]:
        parent = archive.parents[child]
        if parent >= 0 and archive.states.live(parent):
            before, after = archive.state(parent), archive.state(child)
            if emulator.view(before)[byte] > emulator.view(after)[byte]:
                sites.append(before)
                if len(sites) == wanted:
                    break
    return sites


def spent_by_a_button(sites, byte, map_):
    """True when one button spends the byte at once and nothing else does; None when too few sites to tell. Enough
    sites but few where presses differ is a no: whatever is pressed, it's spent alike (a clock, an enemy's timer). map_
    runs the presses, as in paired_reaches."""
    if len(sites) < MIN_SITES:
        return None
    actions = ACTIONS[:pickable(ACTIONS)]
    bits = sorted({bit for action in actions for bit in range(16) if action >> bit & 1})
    pressed, unpressed = np.zeros((16, 2)), np.zeros((16, 2))  # [spends, presses]
    reacting = 0
    for spends in map_(functools.partial(spent_by_each_action, byte), sites):
        if any(spends) and not all(spends):
            reacting += 1
            for action, spent in zip(actions, spends):
                for bit in bits:
                    (pressed if action >> bit & 1 else unpressed)[bit] += (spent, 1)
    if reacting < MIN_REACTING:
        return False
    rate = lambda counts: counts[:, 0] / np.maximum(counts[:, 1], 1)
    clear = (rate(pressed) >= PRESSED_SPENDS) & (rate(unpressed) <= UNPRESSED_SPENDS) & (pressed[:, 1] > 0)
    # Significance too: a byte judged again and again would otherwise pass by luck once (audit Dec 16: 769 junk 5x in S2, "supply" in N2).
    return any(fisher_exact([[pressed[b, 0], pressed[b, 1] - pressed[b, 0]], [unpressed[b, 0], unpressed[b, 1] - unpressed[b, 0]]],
                            alternative="greater")[1] < SURE for b in np.flatnonzero(clear))


def spent_by_each_action(byte, state):
    """Per pickable action, whether pressing it from state spends byte, on this process's emulator (workers.emulator)."""
    import workers
    emulator = workers.emulator()
    spends = []
    for action in ACTIONS[:pickable(ACTIONS)]:
        emulator.load(state)
        before = int(emulator.memory()[byte])
        emulator.run(action, FRAMES_PER_STEP * PRESS_STEPS)
        spends.append(int(emulator.memory()[byte]) < before)
    return spends


def needed(emulator, settings, sites, entry, map_):
    """True when tries from the saves reach more screens, or die less, than the same tries with the hoard list entry
    (hoard.entries: a byte, or some of its bits) cleared."""
    reaches = [(score(held), score(without)) for held, without in paired_outcomes(emulator, settings, sites, entry, map_)]
    better = sum(held > without for held, without in reaches)
    worse = sum(held < without for held, without in reaches)
    return better > worse and binomtest(better, better + worse).pvalue < SURE


def changes_play(emulator, settings, sites, entry, map_):
    """True when, from at least CHANGED_SITES of the saves, tries end differently (other places kept, or a death) with
    the entry cleared."""
    outcomes = paired_outcomes(emulator, settings, sites, entry, map_, ending=True)
    return len({k // PAIRS for k, (held, without) in enumerate(outcomes) if held != without}) >= CHANGED_SITES


def paired_outcomes(emulator, settings, sites, entry, map_, ending=False):
    """PAIRS (outcome held, outcome with the entry cleared) per site. ending: whether beating the game counts as a place;
    score doesn't read it, and looking took nine tenths of the frames of tries from Zelda's saves. map_ runs them: a
    process pool's map spreads them over its processes, with the same result."""
    offset = emulator.state_offsets([hoard.byte(entry)])[0]
    pairs = [(state, without, seed) for state in sites for without in [cleared(state, offset, hoard.mask(entry))] for seed in range(PAIRS)]
    return list(map_(functools.partial(paired_outcome, settings, ending), pairs))


def cleared(state, offset, bits):
    changed = bytearray(state)
    changed[offset] &= ~bits & 0xFF
    return bytes(changed)


def paired_outcome(settings, ending, pair):
    """The outcome of a try from a save and of the same try (same seed) from it with an entry cleared, on this process's
    emulator (workers.emulator)."""
    import explorers
    import workers
    from shared_places import Known
    emulator = workers.emulator()
    state, without, seed = pair
    return tuple(outcome(alone(explorers, lambda: explorers.explore(
        emulator, np.random.default_rng(seed), settings, Known(), 0, s, 0, explorers.place_of_state(emulator, s, settings),
        emulator.scroll(s), pickups=explorers.PickupsUnread, ending=ending))) for s in (state, without))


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


def score(outcome):
    """A try's reach: the screens it kept visits in, all lost if it died."""
    screens = {place[1:3] for place in outcome.places if place[0] == "scroll"}
    return -1 if outcome.died else len(screens)


def supply_test(emulator, settings, archive, rng, byte):
    """The test of a spendable byte on saves drawn now, as judge(map_) -> (verdict, why) (Verdicts.judge): a supply when a
    button spends it at once and nothing else does, in both halves of its spend sites (spent_by_a_button), or when zeroing
    it costs screens or lives (needed). Junk takes a decided no from the buttons (enough spend sites, few where presses
    differ) and zeroing costing nothing. map_ runs its tries."""
    sites = spend_sites(emulator, archive, byte, rng, 2 * SITES)
    def judge(map_):
        halves = [spent_by_a_button(half, byte, map_) for half in (sites[0::2], sites[1::2])]
        if all(halves):
            return True, "supply (a button spends it)"
        if needed(emulator, settings, sites, str(byte), map_):
            return True, "supply (zeroing it costs screens or lives)"
        if None in halves:
            return None, f"too few spend sites a button reacts at ({len(sites)} sites)"
        return False, "junk (no button spends it; zeroing it costs nothing)"
    return judge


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


def gear_test(emulator, settings, archive, held_by, rng, entry):
    """The test of an item entry (gear_candidates), as supply_test's: gear when clearing it in saves holding it changes
    how tries from them end (changes_play)."""
    sites = [archive.state(i) for i in rng.permutation([i for i in held_by[entry] if archive.states.live(i)])[:SITES]]
    def judge(map_):
        if not sites:  # all retired since they were counted (Beside)
            return None, "no live save holds it any more"
        if changes_play(emulator, settings, sites, entry, map_):
            return True, "gear (clearing it changes how tries end)"
        return False, f"not gear (clearing it changed tries from fewer than {CHANGED_SITES} of {len(sites)} saves)"
    return judge


@dataclass
class Verdicts:
    """Each judged key's verdict (a spendable byte: a supply or junk; an item entry: gear or not), judged again once the
    archive has twice the live saves it had: a supply the run hasn't needed yet (missiles before their first door, if no
    button spent them) comes back when the run reaches where it is needed, and a lucky pass doesn't stick (both verdicts
    alike, audit Dec 16). Too few sites to judge keeps a key (dropping a real supply costs more than keeping junk)."""
    kept: dict = field(default_factory=dict)  # key -> saves made when judged
    dropped: dict = field(default_factory=dict)
    doubted: set = field(default_factory=set)  # kept keys judged droppable once since they were last kept
    unsure: dict = field(default_factory=dict)  # keys too few sites could judge, by saves made then: kept, judged again later

    def due(self, made, candidates):
        """The candidates to judge now, in order: never judged, or judged when the archive had made half as many saves."""
        judged = {**self.unsure, **self.kept, **self.dropped}
        return [key for key in sorted(set(candidates)) if key not in judged or made >= 2 * judged[key]]

    def judge(self, made, candidates, test):
        """The candidates dropped now, and lines saying what was judged. made: the saves the archive has made. test(key)
        says (True: keep, False: drop, None: can't tell; why), or None: no verdict yet (Beside), still due. A kept key is dropped only after two drop verdicts in a
        row (S3, Dec 16: too few sites per half read as no, and missiles left the list at 250M frames). Judged again
        when the saves ever made double: --keep-saves caps live saves."""
        said = []
        for key in self.due(made, candidates):
            if (answer := test(key)) is None:
                continue
            verdict, why = answer
            if verdict:
                self.kept[key] = made
                self.doubted.discard(key)
                self.dropped.pop(key, None)
                said.append(f"{key}: {why}")
            elif verdict is None:
                # Can't tell keeps a key, a dropped one too, until the saves made double (code review Dec 16: it stayed
                # junk and was probed again at every relearn).
                self.dropped.pop(key, None)
                self.unsure[key] = made
                said.append(f"{key}: {why}, kept until it can be judged")
            elif key in self.kept and key not in self.doubted:
                self.doubted.add(key)
                self.kept[key] = made
                said.append(f"{key}: WARNING: {why}, after a keep verdict; kept, judged again at {2 * made} saves made")
            else:
                self.dropped[key] = made
                self.kept.pop(key, None)
                self.doubted.discard(key)
                said.append(f"{key}: {why}, judged again at {2 * made} saves made")
        return {key for key in candidates if key in self.dropped}, said


class Unanswered(Exception):
    """A judge asked for tries that aren't all played yet."""


class Beside:
    """
    Verdicts whose tries the search's own workers play among their others (--judge-beside), so nothing waits for them.
    test(key) draws its saves and gives judge(map_) (supply_test, gear_test), one key at a time. A judge is run from its
    start each time all it asked for has come back: map_ hands it the results so far, and queues the tries it asks for next.
    """

    def __init__(self, keys, test, began):
        self.keys, self.test, self.began = list(keys), test, began  # began: the chunk's frames then
        self.verdicts = {}
        self.queued = deque()  # (number, function, item): tries to hand out
        self.played = 0  # tries played, for every key
        self._start()

    def _start(self):
        self.asked, self.back = [], 0  # the results of each map_ its judge asked for (None: not yet), and how many have come
        if not self.done:
            self.judge = self.test(self.keys[len(self.verdicts)])
            self._go_on()

    def _go_on(self):
        answers = iter(self.asked)
        def map_(function, items):
            if (results := next(answers, None)) is None:
                self.asked.append(results := [None] * len(items := list(items)))
                self.queued.extend((k, function, item) for k, item in enumerate(items))
            if None in results:
                raise Unanswered
            return results
        try:
            self.verdicts[self.keys[len(self.verdicts)]] = self.judge(map_)
        except Unanswered:
            return
        self._start()

    def result(self, number, result):
        self.asked[-1][number] = result
        self.back += 1
        self.played += 1
        if None not in self.asked[-1]:
            self._go_on()

    @property
    def done(self):
        return len(self.verdicts) == len(self.keys)

    def behind(self, frames, wait):
        """Whether a worker's next task is one of its tries: its verdicts are to be in when the search relearns next, wait
        frames after it began, and fewer are than the share of the wait gone. No set share: many verdicts take more of
        the workers, none takes nothing."""
        asked = sum(map(len, self.asked))
        progress = (len(self.verdicts) + self.back / max(asked, 1)) / len(self.keys)
        return bool(self.queued) and progress < (frames - self.began) / wait
