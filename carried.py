"""
Items by what they do (--carried-items; beside the items a pickup's freeze vouches for, hoard.item_bytes): an item works
wherever it's carried, a map flag only at home. A byte that goes up and stays (hoard.goes_up_and_stays) is asked in each
room a live save holds it in: press the same buttons with it and with it put back to its value at the run's start. The
emulator is exact, so any difference in what's drawn is the byte's doing. A room answers once, so a flag's home can't
prove it by answering again and again. That it stays is proven first, by the saves its holders lead to: a young tally takes
a busy byte for one that seldom changes (Zelda, Dec 22: three such within 1.3M frames).

An item nobody hoards is lost on known ground, where a longer path to the same place loses: Zelda's sword was kept at 5.5M
frames and stood in four rooms only by 60M. So a byte not settled yet that changes play where it is held is hoarded
meanwhile, as an amount, not an item (on_trial).
"""
import math

import numpy as np

import hoard
from controls import FRAMES_PER_STEP
from nes import SPRITE_PAGE
from places import room_of
from supplies import MOST, PRESSES, SURE, Evidence, even_odds

STEPS = 60
LOOKS = range(19, STEPS, 10)  # steps after which what's drawn is compared: not the first ones, where the game may be putting the byte right
ROOMS_AT_ONCE = 12
QUESTIONS = ("putting it back changes what's drawn",)
# Log odds of an item against junk: measured over 254 rooms of 5 known items' holders in Zelda and Metroid 84% changed (the
# least telling item 54%), over 6,202 rooms of other bytes that go up and stay 3% (single map flags up to 40%).
CHANGED = {True: math.log(0.7 / 0.1), False: math.log(0.3 / 0.9)}
# Log odds of a byte that stays against a busy one, from a save made by a holder: it still has its value, or not.
KEPT = {True: math.log(0.99 / 0.9), False: math.log(0.01 / 0.1)}


class Carried:
    """What is known of the bytes that go up and stay: the rooms of live saves holding each, and the evidence."""

    def __init__(self, archive, listed, emulator):
        """listed: the bytes the archive's hoard list has as items for this rule, proven before a resume."""
        self.archive, self.emulator = archive, emulator
        made = len(archive.places)
        self.evidence = Evidence(QUESTIONS, {b: np.array([MOST]) for b in listed}, dict.fromkeys(listed, made))
        self.start = archive.tally["origin"]
        self.staying = np.zeros(len(self.start))  # per byte, the log odds that it stays
        self.staying[list(listed)] = MOST
        self.unasked, self.asked = {}, {}  # byte -> {room: the newest save there holding it}; -> rooms that answered
        self.ripe = set()  # bytes that stay, whose unasked rooms could prove them
        self.tried_at = {}  # byte -> saves made when it was last asked for a trial
        self.promising = set()  # bytes that changed play then
        self.watch()
        for i in np.flatnonzero(archive.active.view()).tolist():
            self.note(i, emulator.memory(archive.state(i)), room_of(archive.places[i]))

    def items(self):
        """The bytes proven, as long as they still go up and stay."""
        return {b for b in self.evidence.proven() & self.stays if self.staying[b] >= SURE}

    def watch(self):
        """Watches the bytes that go up and stay by the tally as it is, but those settled until their verdict is due again."""
        tally, made = self.archive.tally, len(self.archive.places)
        self.risen = np.count_nonzero(tally["up"])
        self.stays = set(np.flatnonzero(hoard.goes_up_and_stays(tally)).tolist()) - set(SPRITE_PAGE.tolist())
        self.watched = np.array([b for b in sorted(self.stays) if self.evidence.verdict(b) == "can't tell" or self.evidence.due(b, made)], np.int64)

    def kept(self, i, memory, room, parent=None):
        """Save i was kept and tallied; parent: the memory of the save it came from (None: unknown)."""
        if np.count_nonzero(self.archive.tally["up"]) != self.risen:  # a byte rose for the first time
            self.watch()
        if parent is not None:
            held = self.watched[parent[self.watched] > self.start[self.watched]]
            self.staying[held] = np.clip(self.staying[held] + np.where(memory[held] == parent[held], KEPT[True], KEPT[False]), -MOST, MOST)
        self.note(i, memory, room)

    def note(self, i, memory, room):
        for b in self.watched[memory[self.watched] > self.start[self.watched]].tolist():
            if room not in self.asked.get(b, ()):
                self.unasked.setdefault(b, {})[room] = i
            if self.staying[b] >= SURE and len(self.unasked.get(b, ())) >= self.needed(b):
                self.ripe.add(b)

    def on_trial(self):
        """The bytes to hoard until they are settled: each asked once, at the newest live save holding it, and again once the
        archive has made twice the saves."""
        made, played = len(self.archive.places), {}
        open_ = {b for b in self.stays if self.evidence.verdict(b) == "can't tell" and self.staying[b] > -SURE}
        for b in open_:
            live = [i for i in self.unasked.get(b, {}).values() if self.archive.active[i]]
            if live and made >= 2 * self.tried_at.get(b, 0):
                self.tried_at[b] = made
                if self.changes(max(live), b, played):
                    self.promising.add(b)
        return self.promising & open_

    def needed(self, b):
        """The rooms that would prove b if all said yes."""
        return max(1, math.ceil((SURE - np.max(self.evidence.odds.get(b, 0))) / CHANGED[True]))

    def judge(self):
        """Asks about the ripe bytes. Whether the items changed, and lines saying what was judged."""
        before, said, played = self.items(), [], {}
        for b in sorted(self.ripe):
            # A retired save's room waits: the save that beat it there is noted if it holds b.
            rooms = self.unasked[b] = {room: i for room, i in self.unasked[b].items() if self.archive.active[i]}
            asked = list(rooms)[:ROOMS_AT_ONCE]
            if len(asked) >= self.needed(b):
                changed = [self.changes(rooms.pop(room), b, played) for room in asked]
                self.asked.setdefault(b, set()).update(asked)
                was = self.evidence.verdict(b)
                self.evidence.add(b, [[CHANGED[c]] for c in changed], len(self.archive.places))
                if self.evidence.verdict(b) != was:
                    said.append(f"{b}: {self.evidence.verdict(b)}, changed what's drawn in {sum(changed)} of {len(changed)} more rooms ({len(self.asked[b])} so far)")
        self.ripe = set()
        self.watch()
        return self.items() != before, said

    def changes(self, i, b, played):
        """Whether putting b back changes play from save i. played: {save: what was drawn with nothing put back}."""
        state, buttons = self.archive.state(i), even_odds(np.random.default_rng(i), STEPS)
        if i not in played:
            played[i] = self.drawn(state, buttons)
        at = int(self.emulator.state_offsets([b])[0])
        return self.drawn(state[:at] + bytes([self.start[b]]) + state[at + 1:], buttons) != played[i]

    def drawn(self, state, buttons):
        """The sprites and the scroll after each of LOOKS steps of buttons from state."""
        self.emulator.load(state)
        seen = []
        for step, button in enumerate(buttons):
            self.emulator.run(PRESSES[button], FRAMES_PER_STEP)
            if step in LOOKS:
                now = self.emulator.save()
                seen.append((self.emulator.block(now, "SPRT"), self.emulator.scroll(now)))
        return seen
