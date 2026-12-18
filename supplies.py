"""
Which spendable bytes are supplies worth hoarding (Josh, Dec 15). Two kinds, either is enough:
a button spends it directly (missiles: fire, and it drops; no press, no drop), or zeroing it costs screens or lives
(energy). Junk the spend test lets through, like an enemy's countdown or a clock, passes neither, and on the hoard
list it only splits saves that should beat each other. Tested on R4's saves before building (FINDINGS, Dec 15).
"""

import functools
from dataclasses import dataclass, field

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
HELD_BY = 1000  # a scale is the most that more than one in this many of an entry's holders held


def count_held(held, holdings, hoard_list):
    """One kept save: held ({entry: {amount: kept saves that held it}}) counts what it holds of each spendable entry."""
    for k, entry in hoard.spendable_entries(hoard_list):
        if holdings[k]:
            amounts = held.setdefault(entry, {})
            amounts[holdings[k]] = amounts.get(holdings[k], 0) + 1


def scale(amounts):
    """What a full load of an entry is, from its count_held amounts: the most that more than one in HELD_BY of the kept
    saves holding any held. Not the most ever held: 61 glitched saves of Q4's 3.6M holders read energy as 153, the
    honest most being 41 (this gives 40, and missiles' 15 of 15)."""
    few = sum(amounts.values()) / HELD_BY
    above = 0
    for amount in sorted(amounts, reverse=True):
        above += amounts[amount]
        if above > few:
            return amount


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


def needed(emulator, settings, sites, byte, map_):
    """True when tries from the saves reach more screens, or die less, than the same tries with the byte at 0."""
    reaches = paired_reaches(emulator, settings, sites, byte, map_)
    better = sum(held > without for held, without in reaches)
    worse = sum(held < without for held, without in reaches)
    return better > worse and binomtest(better, better + worse).pvalue < SURE


def paired_reaches(emulator, settings, sites, byte, map_):
    """PAIRS (reach held, reach with the byte at 0) per site. map_ runs them: a process pool's map spreads them over its
    processes, with the same result."""
    offset = emulator.state_offsets([byte])[0]
    pairs = [(state, zeroed(state, offset), seed) for state in sites for seed in range(PAIRS)]
    return list(map_(functools.partial(paired_reach, settings), pairs))


def zeroed(state, offset):
    changed = bytearray(state)
    changed[offset] = 0
    return bytes(changed)


def paired_reach(settings, pair):
    """The reach of a try from a save and of the same try (same seed) from it with the byte at 0, on this process's
    emulator (workers.emulator)."""
    import explorers
    import workers
    from shared_places import Known
    emulator = workers.emulator()
    state, without, seed = pair
    return tuple(score(alone(explorers, lambda: explorers.explore(
        emulator, np.random.default_rng(seed), settings, Known(), 0, s, 0, explorers.place_of_state(emulator, s, settings),
        emulator.scroll(s)))) for s in (state, without))


def alone(explorers, try_):
    """A probe try with fresh worker-globals, put back after: no try changes what the run's or the next probe's sees
    (code review Dec 16: swapped once per byte, the held try of each pair leaked into the zeroed one)."""
    kept = explorers._records, explorers._seen, explorers._waits_end, explorers._drifting
    try:
        explorers._records, explorers._seen, explorers._waits_end, explorers._drifting = explorers.RecordSpotter(), None, set(), {}
        return try_()
    finally:
        explorers._records, explorers._seen, explorers._waits_end, explorers._drifting = kept


def score(segment):
    """A try's reach: the screens it kept visits in, all lost if it died."""
    screens = {place[1:3] for place, _ in segment.candidates if place[0] == "scroll"}
    return -1 if segment.died else len(screens)


@dataclass
class Verdicts:
    """Each judged byte's verdict, judged again once the archive has twice the live saves it had: a supply the run
    hasn't needed yet (missiles before their first door, if no button spent them) comes back when the run reaches where
    it is needed, and a lucky pass doesn't stick (both verdicts alike, audit Dec 16). Too few sites to judge keeps a
    byte (dropping a real supply costs more than keeping junk)."""
    supplies: dict = field(default_factory=dict)  # byte -> saves made when judged
    junk: dict = field(default_factory=dict)
    doubted: set = field(default_factory=set)  # supplies judged junk once since they were last a supply
    unsure: dict = field(default_factory=dict)  # bytes too few sites could judge, by saves made then: kept, judged again later

    def judge(self, emulator, settings, archive, candidates, rng, map_):
        """The candidates (bytes) judged junk now; and lines saying what was judged. Junk takes a decided no: enough
        spend sites in both button samples and few where presses differ (spent_by_a_button), and zeroing it costing
        nothing; "can't tell" (too few sites) keeps a byte. A supply
        leaves only after two junk verdicts in a row (S3, Dec 16: too few sites per half read as no, and missiles left
        the list at 250M frames). Judged again when the saves ever made double: --keep-saves caps live saves. map_
        runs the probe tries (needed)."""
        made = len(archive.places)
        said = []
        for byte in sorted(set(candidates)):
            judged = self.junk.get(byte, self.supplies.get(byte, self.unsure.get(byte)))
            if judged is not None and made < 2 * judged:
                continue
            sites = spend_sites(emulator, archive, byte, rng, 2 * SITES)
            halves = [spent_by_a_button(half, byte, map_) for half in (sites[0::2], sites[1::2])]
            if all(halves) or needed(emulator, settings, sites, byte, map_):
                self.supplies[byte] = made
                self.doubted.discard(byte)
                self.junk.pop(byte, None)
                said.append(f"{byte}: supply ({'a button spends it' if all(halves) else 'zeroing it costs screens or lives'})")
            elif None in halves:
                # Can't tell keeps a byte, a junk one too, until the saves made double (code review Dec 16: it stayed
                # junk and was probed again at every relearn).
                self.junk.pop(byte, None)
                self.unsure[byte] = made
                said.append(f"{byte}: too few spend sites a button reacts at ({len(sites)} sites), kept until it can be judged")
            elif byte in self.supplies and byte not in self.doubted:
                self.doubted.add(byte)
                self.supplies[byte] = made
                said.append(f"{byte}: WARNING: a supply judged junk once; kept, judged again at {2 * made} saves made")
            else:
                self.junk[byte] = made
                self.supplies.pop(byte, None)
                self.doubted.discard(byte)
                said.append(f"{byte}: junk (no button spends it; zeroing it costs nothing), judged again at {2 * made} saves made")
        return {b for b in candidates if b in self.junk}, said
