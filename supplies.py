"""
Which spendable bytes are supplies worth hoarding (--supply-rules, Josh, Dec 15). Two kinds, either is enough:
a button spends it directly (missiles: fire, and it drops; no press, no drop), or zeroing it costs screens or lives
(energy). Junk the spend test lets through, like an enemy's countdown or a clock, passes neither, and on the hoard
list it only splits saves that should beat each other. Tested on R4's saves before building (FINDINGS, Dec 15).
"""

from dataclasses import dataclass, field

import numpy as np
from scipy.stats import binomtest

from controls import ACTIONS, FRAMES_PER_STEP, pickable

SITES = 30  # saves just before the byte fell, per test
EXAMINED = 4000  # saves looked at to find them
PRESS_STEPS = 2
MIN_REACTING = 5  # sites where some presses spend it and others don't, before a press can be judged
PRESSED_SPENDS = 0.5  # the button spends it at least this often...
UNPRESSED_SPENDS = 0.05  # ...and without it, about never (769: 0.71 vs 0.19 fails; missiles: 0.85 vs 0.00 pass)
PAIRS = 4  # tries per site with the same buttons from the save and from it with the byte at 0
SURE = 0.01


def spend_sites(emulator, archive, byte, rng):
    """Live saves whose live child holds less of byte: where it was spent."""
    sites = []
    for child in rng.permutation(np.flatnonzero(archive.active.view()))[:EXAMINED]:
        parent = archive.parents[child]
        if parent >= 0 and archive.states.live(parent):
            before, after = archive.state(parent), archive.state(child)
            if emulator.view(before)[byte] > emulator.view(after)[byte]:
                sites.append(before)
                if len(sites) == SITES:
                    break
    return sites


def spent_by_a_button(emulator, sites, byte):
    """True when one button spends the byte at once and nothing else does; None when too few sites react to tell."""
    actions = ACTIONS[:pickable(ACTIONS)]
    bits = sorted({bit for action in actions for bit in range(16) if action >> bit & 1})
    pressed, unpressed = np.zeros((16, 2)), np.zeros((16, 2))  # [spends, presses]
    reacting = 0
    for state in sites:
        spends = []
        for action in actions:
            emulator.load(state)
            before = int(emulator.memory()[byte])
            emulator.run(action, FRAMES_PER_STEP * PRESS_STEPS)
            spends.append(int(emulator.memory()[byte]) < before)
        if any(spends) and not all(spends):
            reacting += 1
            for action, spent in zip(actions, spends):
                for bit in bits:
                    (pressed if action >> bit & 1 else unpressed)[bit] += (spent, 1)
    if reacting < MIN_REACTING:
        return None
    rate = lambda counts: counts[:, 0] / np.maximum(counts[:, 1], 1)
    return bool(np.any((rate(pressed) >= PRESSED_SPENDS) & (rate(unpressed) <= UNPRESSED_SPENDS) & (pressed[:, 1] > 0)))


def needed(emulator, settings, sites, byte):
    """True when tries from the saves reach more screens, or die less, than the same tries with the byte at 0."""
    import explorers
    from shared_places import Known
    kept_records, explorers._records = explorers._records, explorers.RecordSpotter()  # the probe's tries stay the probe's
    try:
        return _needed(emulator, settings, sites, byte, explorers, Known)
    finally:
        explorers._records = kept_records


def _needed(emulator, settings, sites, byte, explorers, Known):
    better = worse = 0
    for state in sites:
        offset = emulator.state_offsets([byte])[0]
        zeroed = bytearray(state)
        zeroed[offset] = 0
        for seed in range(PAIRS):
            held, without = (score(explorers.explore(emulator, np.random.default_rng(seed), settings, Known(), 0, s, 0,
                                                     explorers.place_of_state(emulator, s, settings), emulator.scroll(s)))
                             for s in (state, bytes(zeroed)))
            better += held > without
            worse += held < without
    return better > worse and binomtest(better, better + worse).pvalue < SURE


def score(segment):
    """A try's reach: the screens it kept visits in, all lost if it died."""
    screens = {place[1:3] for place, _ in segment.candidates if place[0] == "scroll"}
    return -1 if segment.died else len(screens)


@dataclass
class Verdicts:
    """Each judged byte's verdict. A supply stays one. Junk is judged again once the archive has twice the saves it
    had: a supply the run hasn't needed yet (missiles before their first door, if no button spent them) comes back
    when the run reaches where it is needed. Too few sites to judge keeps a byte (dropping a real supply costs more
    than keeping junk)."""
    supplies: set = field(default_factory=set)
    junk: dict = field(default_factory=dict)  # byte -> live saves when judged

    def judge(self, emulator, settings, archive, candidates, rng):
        """The candidates (bytes) judged junk now; and lines saying what was judged."""
        live = int(archive.active.view().sum())
        said = []
        for byte in sorted(set(candidates) - self.supplies):
            if byte in self.junk and live < 2 * self.junk[byte]:
                continue
            sites = spend_sites(emulator, archive, byte, rng)
            if len(sites) < MIN_REACTING:
                self.junk.pop(byte, None)
                said.append(f"{byte}: {len(sites)} spend sites, kept until it can be judged")
                continue
            by_button = spent_by_a_button(emulator, sites, byte)
            if by_button or needed(emulator, settings, sites, byte):
                self.supplies.add(byte)
                self.junk.pop(byte, None)
                said.append(f"{byte}: supply ({'a button spends it' if by_button else 'zeroing it costs screens or lives'})")
            else:
                self.junk[byte] = live
                said.append(f"{byte}: junk (no button spends it; zeroing it costs nothing), judged again at {2 * live} live saves")
        return {b for b in candidates if b in self.junk}, said
