"""
The walls: hard spots of the winning route, each a start save and a success test (go_explore --stop-when, compare.py),
and for some a progress score short of passing (PROGRESS).
"""
import os
from pathlib import Path

from emulator import Emulator
from explorers import ROM
from metroid import CURRENT_MISSILES, MAP_X, MAP_Y, ROOM_Y, at

brinstar = lambda v: (int(v[0x74]) or 0x10) == 0x10
cell = lambda v: (int(v[MAP_Y]), int(v[MAP_X]))
armed = lambda v: brinstar(v) and int(v[at(CURRENT_MISSILES)]) >= 5  # a red door takes 5 missile hits
SHAFT = {(14, 6), (15, 6), (16, 6), (17, 6), (18, 6), (19, 6), (18, 7), (19, 7), (18, 8)}
WALLS = {
    "kraid-fight":    ("cache/kraid-honest-farmed.state", lambda v: v[at(0x687B)] & 3),
    "kraid-shaft":    ("cache/after-kraid-brinstar.state", lambda v: brinstar(v) and cell(v) not in SHAFT and cell(v)[0] <= 14),
    "column-11":      ("cache/col11-bottom.state", lambda v: brinstar(v) and cell(v)[0] <= 7 and cell(v)[1] >= 12),
    "lava-corridor":  ("cache/lava-edge-farmed.state", lambda v: v[0x74] == 0x14),
    "ridley-door":    ("cache/ridley-door.state", lambda v: v[0x74] == 0x14 and cell(v) == (29, 17) and any(v[0x040F + 16 * k] & 0x40 and v[at(0x6AF4) + 16 * k] for k in range(6))),
    "ridley-fight":   ("cache/ratchet-2.state", lambda v: v[at(0x687C)] & 3),
    "ridley-exit":    ("cache/ridley-exit.state", lambda v: v[0x74] == 0x11),
    "ice-beam":       ("cache/col18-door.state", lambda v: v[at(0x6878)] & 0x80),
    "tourian-entry":  ("cache/col11-top.state", lambda v: v[0x74] == 0x13),
    "missile-door":   ("cache/tourian-20m.state", lambda v: v[0x74] == 0x13 and cell(v)[0] >= 8 and cell(v)[1] == 10),
    "zebetites":      ("cache/mb-rich2.state", lambda v: int(v[0x98]) >= 1),
    "mother-brain":   ("cache/mb-rich3.state", lambda v: int(v[0x98]) == 6),
    "escape":         ("cache/escape-honest.state", lambda v: v[at(0x6883)]),
    # From the game's start: through the first corridor's door into the first shaft (map column 11). Not a wall a
    # hand-place chain picked, so it doesn't favor either kind of place.
    "first-shaft":    ("cache/power-on.state", lambda v: int(v[MAP_X]) == 11),
    # Skill walls from saves the full-game chains really reached (Nov 29-30), where they stalled without hand steps:
    # carry missiles back up to the Long Beam's red door; fight Kraid from an arrival at 40 energy; finish Ridley
    # from 112 HP with 50 energy. See PROGRESS for how far a run got when it didn't break one.
    "long-beam":      ("cache/start-first-missiles.state", lambda v: int(v[at(0x6878)]) & 0x04),
    "kraid-kill":     ("cache/chain-kraid-room.state", lambda v: v[at(0x687B)] & 3),
    # Kraid from the full run ac-m11's richest save beside his room (142 energy, 10 missiles): a real arrival.
    "kraid-arrival":  ("cache/m11-rich-29-10.state", lambda v: v[at(0x687B)] & 3),
    # The same arrival edited to 2 full tanks + 99 and 15/15 missiles (diagnostic: does the fight need more resources?).
    "kraid-full":     ("cache/m11-rich-full.state", lambda v: v[at(0x687B)] & 3),
    "ridley-kill":    ("cache/chain-ridley-low.state", lambda v: v[at(0x687C)] & 3),
    # The Morph Ball, from power-on: a minute or two of exploring (run.py's end-to-end test).
    "morph-ball":     ("cache/power-on.state", lambda v: v[at(0x6878)] & 0x10),
    # Into Kraid's room, from a Ridley-killer at his door (scout run travel60, Dec 2).
    "kraid-room":     ("cache/scout-kraid-door.state", lambda v: v[0x74] == 0x12 and cell(v) == (29, 8)),
    # Both bosses beaten in one save: from a Ridley-killer at Kraid's door (scout run travel60, Dec 2).
    "both-bosses":    ("cache/scout-kraid-door.state", lambda v: v[at(0x687B)] & 3 and v[at(0x687C)] & 3),
    # Up the first shaft (column 11) from row 13 to row 12: generic places stalled here from power-on (Dec 3).
    "shaft-climb":    ("cache/shaft-r13.state", lambda v: brinstar(v) and cell(v)[1] == 11 and cell(v)[0] <= 12),
    # From power-on up the first shaft to row 10: the early wall full runs pass or stall at (120M frames: 80 vs 17 rooms).
    "shaft-from-start": ("cache/power-on.state", lambda v: brinstar(v) and cell(v)[1] == 11 and cell(v)[0] <= 10),
    # The same climb from the hand run's highest save still in row 13: just the crossing, cheap to test.
    "shaft-top":      ("cache/shaft-top13.state", lambda v: brinstar(v) and cell(v)[1] == 11 and cell(v)[0] <= 12),
    # Standing armed (10 missiles, 99 energy) in the room beside the Long Beam's red door, from the Nov 30 run ac-m4.
    # Both the Bombs and the Long Beam (item rooms test): from a Long Beam holder without the Bombs, in Norfair.
    "bombs-and-long-beam": ("cache/start-long-beam.state", lambda v: (int(v[at(0x6878)]) & 0x05) == 0x05),
    "long-beam-door": ("cache/door-armed.state", lambda v: int(v[at(0x6878)]) & 0x04),
    # Carrying 5 missiles into the room beside the Long Beam's red door (reddoor.py; the start is a snapshot).
    "red-door":       (None, lambda v: armed(v) and cell(v) == (5, 8)),
}
# Per-save scores for --mark (go_explore), kept as a gapless ladder (see Watch). red-door: 16 px rungs above the floor of
# map row 11 (the first missile tank's row), for saves holding 5 missiles; row 10 is rungs 15-29, row 9 30-44, the door
# room about 90-105.
SCORES = {"red-door": lambda v: (12 * 240 - int(v[MAP_Y]) * 240 - int(v[ROOM_Y])) // 16 if armed(v) else None}


LADDER_GAP = 3  # rungs a climb may skip; one save misfiled by a whole Metroid screen (15 rungs) mustn't score as a climb


def ladder(rungs, floor=-1):
    """A climb scored from {rung: frames when first reached} (keys may be JSON strings), counting rungs above floor (the
    best the start held): rungs reached, the highest, and gapless: how high it climbed skipping at most LADDER_GAP rungs
    at a time, so one misfiled save can't score a climb (audit, Dec 4 ~23:50)."""
    above = sorted(k for k in map(int, rungs) if k > floor)
    top = floor + 1
    for k in above:
        if k - top > LADDER_GAP:
            break
        top = k + 1
    frames = {int(k): v for k, v in rungs.items()}
    return {"rungs": len(above), "highest": above[-1] - floor if above else 0, "gapless": top - floor - 1,
            "frames at each rung": {k: frames[k] for k in above}}


class Watch:
    """What a run's new saves passed, by the grading lens (never shown to the explorer): the --stop-when wall, the --mark
    wall, and the mark's score as a gapless ladder above floor, the best rung the start already held (rungs at or below it
    were reached before: audit, Dec 4 ~23:30), so one misfiled save, e.g. a map row read a row off, can't score a climb."""

    def __init__(self, stop_when=None, mark=None, floor=-1, walls=None):
        walls = WALLS if walls is None else walls
        self.stop = walls[stop_when][1] if stop_when else None
        self.mark = walls[mark][1] if mark else None
        self.score = SCORES.get(mark)
        self.passed_at = self.marked_at = None
        self.rungs = {}  # rung -> frames when first reached
        self.floor = floor

    def see(self, view, frames):
        """A new save's memory view, at the run's frame count: whether it passes the stop wall."""
        if self.mark and self.marked_at is None and self.mark(view):
            self.marked_at = frames
        rung = self.score(view) if self.score else None
        if rung is not None:
            self.rungs.setdefault(rung, frames)
        passed = bool(self.stop and self.stop(view))
        if passed and self.passed_at is None:
            self.passed_at = frames
        return passed

    def summary(self):
        return {"passed at frames": self.passed_at, "marked at frames": self.marked_at, "floor": self.floor} | ladder(self.rungs, self.floor)

BOSS_HP, BOSS_FLAG = 0x040B, 0x040F  # enemy slot 0's health and mini-boss flag (bit 6): diagnostic only


def boss_damage(start_hp):
    """A fight's progress: health taken off the boss (all of it once he's gone) over the run's saves."""
    def progress(views, test):
        if any(test(v) for v in views):
            return start_hp
        present = [int(v[BOSS_HP]) for v in views if int(v[BOSS_FLAG]) & 0x40]
        return start_hp - min(present) if present else 0
    return progress


SCROLL_Y, SCROLL_SAFE = 0xFC, 16  # Metroid's vertical scroll (grading only); px from the wrap a height is trusted


def climb(start):
    """A shaft climb's progress: the most pixels any save got above the start save (map row * 240 + on-screen y), in
    column 11. Measured from the start state itself: the archive's first live save needn't be it (it can be retired)."""
    height = lambda v: int(v[MAP_Y]) * 240 + int(v[ROOM_Y])
    begin = []

    def progress(views, test):
        if not begin:
            begin.append(height(Emulator(os.environ["QUICKNES_CORE"], ROM).view(Path(start).read_bytes())))
        # The map row follows the camera, not Samus: near the vertical scroll's wrap it reads a row off, and the best
        # single save scored 240-480 px too high (audit, Dec 4 ~08:30). Saves with the scroll near the wrap don't count.
        heights = [height(v) for v in views if brinstar(v) and int(v[MAP_X]) == 11 and SCROLL_SAFE <= int(v[SCROLL_Y]) <= 239 - SCROLL_SAFE]
        return max(0, begin[0] - min(heights)) if heights else 0
    return progress


PROGRESS = {"shaft-climb": climb("cache/shaft-r13.state"), "shaft-from-start": climb("cache/shaft-foot.state"), "shaft-top": climb("cache/shaft-top13.state"), "kraid-kill": boss_damage(96), "kraid-arrival": boss_damage(96), "kraid-full": boss_damage(96), "ridley-kill": boss_damage(112),  # other walls: map cells reached
            "long-beam-door": lambda views, test: 100 * any(test(v) for v in views)}  # passing is the whole point here
