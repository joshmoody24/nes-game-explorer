"""
Worker processes that press random buttons from saved states, one emulator each.

Each worker knows the archive's places and the visits kept at each, so it can send back only states that are new or
better. The main process keeps an append-only log of (place, visit) updates: workers share a snapshot of it
(shared_places) and are sent what follows.
"""

import atexit
import dataclasses
from collections import deque
from concurrent.futures import ProcessPoolExecutor
import cProfile
import os
import queue
import threading
import zlib
from dataclasses import dataclass
from multiprocessing import get_context
from multiprocessing.connection import wait

import numpy as np

from controls import FRAMES_PER_STEP, actions
from emulator import Emulator, button_mask
import hoard
from keep import Visit, beats
from nes import BLOCK, SCREEN_SIZE, player_part, player_values, scroll_place, sprite_look, world_position
from places import room_of
import shared_places

import game
from looks import screen_look


GAME = game.current()
ROM = GAME.rom


@dataclass(frozen=True)
class Settings:
    steps_per_segment: int = 50
    # Hoarding: comma-separated memory indices (memory() numbering, optionally "index:scale") of things random
    # play spends. Each place keeps every visit that no other visit beats on all of them (see keep.beats), so
    # nothing is traded for anything else; a state holding more can become one holding less, not back. Empty
    # keeps just the shortest path.
    hoard_list: str = ""  # relearned from the archive as the run goes (go_explore.relearn_keep, hoard.py)
    # memory() indices of the player's position, comma-separated; go_explore fills it in (see contingency.py).
    player_bytes: str = ""
    player_per_axis: int = 1  # how many controller-driven bytes per direction contingency picks (copies add places)
    player_y_screen: bool = False  # the height byte is a screen y even when the x byte counts on the background (go_explore checks)
    player_x_scrolled: bool = False  # the x byte counts on the background, so screen x = x byte - scroll x (go_explore checks)
    # One measurement per axis: place position = the player's world position (dead-reckoned camera + the player's offset
    # on screen), with no separate player part, so the camera and a player byte never count the same move twice.
    player_world: bool = True
    # Places in blocks of this many BLOCKs (--place-grain; 64 px reached 15 rooms vs 42 at 16 px in 85M frames, Dec 15): R4 kept ~140 16-px places per map room and their
    # first sightings were most of its map finds; 64 px still gives ~4 steps per screen up a shaft (FINDINGS Dec 15).
    # A try starts from its save's exact position (archive.positions), so a coarser place doesn't lose dead reckoning.
    # Below 1 is finer than BLOCK: 0.5 is 8 px.
    place_grain: float = 1.0
    # Bare-ward options (FINDINGS Dec 18 "Bisect"): a bare Go-Explore crossed Brinstar's lava corridor where this one stalled.
    item_places: bool = False  # a place includes the save's item set (hoard.items_held): a new item set is a new place, with its own saves and tries
    fight_progress: str = ""  # temporary: "line" or "first" (keep.PROGRESS_LINE, keep.PROGRESS_FIRST); tries note their Runs
    plain_tries: bool = False  # every try presses the plain buttons (no turbo copies) at even odds, with one repeat chance and one length: no inherited styles, no long tries


SCROLL_RANGE = tuple(2 * s for s in SCREEN_SIZE)  # the picture chip scrolls over two name tables each way


def travelled(start_place, scroll):
    """Where dead reckoning starts a try: the exact position its start place stands for (see nes.BLOCK)."""
    if start_place[0] != "scroll":
        return scroll
    return tuple(b * BLOCK + s % BLOCK for b, s in zip(start_place[3:5], scroll))


def camera_move(previous_scroll, scroll):
    """The camera's move between two scroll readings, each axis the short way round; a flip of exactly one name table
    (half the scroll range) is no move."""
    moves = (((s - q + r // 2) % r - r // 2, r) for q, s, r in zip(previous_scroll, scroll, SCROLL_RANGE))
    return tuple(0 if abs(m) == r // 2 else m for m, r in moves)


def room_load(previous_scroll, scroll):
    """Whether the camera jumped (a room load) rather than moved."""
    return any(abs(m) > GAME.cut for m in camera_move(previous_scroll, scroll))


def moved(position, previous_scroll, scroll, block):
    """position plus the camera's move between two scroll readings, each axis taken the short way round. A jump
    (see GAME.cut) isn't travel: it moves position only by the jump's remainder modulo block, which keeps position and scroll
    in step modulo block (travelled relies on that) and keeps position continuous across a room change."""
    def step(p, q, s, r):
        move = (s - q + r // 2) % r - r // 2
        return p + (move if abs(move) <= GAME.cut else (move + block // 2) % block - block // 2)
    return tuple(step(p, q, s, r) for p, q, s, r in zip(position, previous_scroll, scroll, SCROLL_RANGE))


def within_a_screen(a, b):
    return all(abs(p - q) <= size for p, q, size in zip(a, b, SCREEN_SIZE))


def flipped(camera_move, player_move):
    """Whether a camera move was a flip to the next screen: the camera moved at least half a screen along an axis while
    the player, on screen, was carried at least half a screen the other way (a Zelda screen change, a Metroid door). A
    scrolling camera follows the player instead."""
    return any(abs(c) >= s / 2 and abs(p) >= s / 2 and c * p < 0 for c, p, s in zip(camera_move, player_move, SCREEN_SIZE))


def recognise(anchors, noted, look, position, scroll, settled, lost):
    """Dead reckoning checked against looks, at a settle (GAME.settle_steps after a camera jump: a door, an elevator, a
    respawn, any teleport) or a stop (the camera still GAME.settle_steps steps): (position, lost) after seeing look.
    anchors maps each look to its first sighting's origin (position minus scroll), or None once seen more than a screen
    from it (a look many rooms share: Brinstar's row 7 repeats every 4 screens); new entries also go into noted.
    A settle within a screen of the first sighting snaps there. A lost try (the game waited, so dead reckoning has
    nothing to say: a game over resumes at the area's entrance) notes nothing until a known, trusted look places it at
    any distance. Snapping at any distance after every jump glued look-alike rooms (9% of a replay's Brinstar steps 4
    screens off); placing respawns by the scroll filed gen9's Norfair respawns 19 screens off, a second copy of
    Brinstar and Norfair (FINDINGS "Respawn copies")."""
    here = tuple(p - s for p, s in zip(position, scroll))
    origin = anchors.get(look, ())
    if lost:
        return (tuple(o + s for o, s in zip(origin, scroll)), False) if origin not in ((), None) else (position, True)
    if origin == ():
        noted[look] = anchors[look] = here
    elif origin is not None and within_a_screen(origin, here):
        return (tuple(o + s for o, s in zip(origin, scroll)) if settled else position), False
    elif origin is not None:
        noted[look] = anchors[look] = None
    return position, False


def place_width(emulator, state, settings):
    """How long explore()'s scroll places are from state. Not place_of_state's: under player_world it still adds the
    player part (so the run's start save has a place of its own length)."""
    values = () if settings.player_world else player_values(emulator.view(state), settings)
    return len(place_of(scroll_place((0, 0)) + player_part(values), (), dataclasses.replace(settings, hoard_list="")))


def place_of(place, held, settings):
    """A save's place: where it is (GAME.place), and under item_places what items it holds (hoard.items_held)."""
    return place + (tuple(sorted(hoard.items_held(held, settings.hoard_list))),) if settings.item_places else place


class Runs:
    """How each byte moved, step by step, while a try stays in the room it started in (--fight-progress): a boss's health
    goes one way, a hit at a time, only within his fight (hoard.room_leader)."""

    def __init__(self, room, size):
        self.room, self.staying = room, True
        self.downs, self.ups = np.zeros(size, np.int32), np.zeros(size, np.int32)

    def step(self, room, lost, changed, went_down):
        self.staying = self.staying and room == self.room and not lost  # a lost try's room is a guess
        if self.staying:
            self.downs[changed[went_down]] += 1
            self.ups[changed[~went_down]] += 1

    def found(self):
        downs, ups = self.downs, self.ups
        return (self.room, np.flatnonzero((downs >= 2) & (ups == 0)).tolist(), np.flatnonzero((ups >= 2) & (downs == 0)).tolist(),
                np.flatnonzero((downs > 0) & (ups > 0)).tolist())


def holdings_at(memory, place, settings):
    """What a save at place holds (GAME.holdings), its progress entry read as how far its room's byte went (hoard.placed)."""
    return hoard.placed(GAME.holdings(memory, settings), memory, room_of(place), settings.hoard_list)


def place_of_state(emulator, state, settings):
    """The place of a stored state with no history."""
    return scroll_place(emulator.scroll(state), settings.place_grain) + player_part(player_values(emulator.view(state), settings))


@dataclass
class Segment:
    """What one stretch of random buttons found: ((place, kind), (state, path length from the start, supplies, position,
    look)) for each visit no kept visit beats (see keep.beats), several at a place when none beats another."""
    start: int  # archive index it started from
    candidates: list
    frames: int
    gaps: list  # for each new place, steps since the previous new place (or since the segment began)
    actions: bytes  # index into controls.actions(True) for every step, so it can be replayed exactly
    start_checksum: int  # zlib.crc32 of the start state; a replay is only valid from a state that matches
    died: bool = False  # ended in game over
    style: bytes = None  # the button odds (log weights, float16) this try used; what it found inherits them
    hoard_list: str = ""  # the hoarded bytes its supplies follow (the main process may have relearned since)
    anchors: dict = None  # looks first seen on this try, or found ambiguous: look -> origin (position minus scroll) or None (see recognise)
    respawned_at: int = None  # the step a respawn re-placed this try (see explore), or None
    acquired: list = None  # (byte, value): bytes that rose past this worker's highest in a freeze the game left by itself (see explore)
    watched: dict = None  # GAME.watch's values that moved during the try: {name: (lowest, highest)}, for graders only
    milestones: dict = None  # GAME.milestones this try turned true and kept true to its end: {name: (step, state then, steps held)}
    blips: dict = None  # GAME.milestones this try turned true that turned false again: {name: most steps held}
    in_play: list = None  # item bytes this try saw change with no pickup freeze after (see explore)
    runs: tuple = None  # --fight-progress: (start room, bytes that moved there at 2+ steps only down, only up, both ways) (Runs)


def watching(ranges, values):
    """ranges ({name: (lowest, highest)}) widened to hold values (GAME.watch's)."""
    return ranges | {k: (min(v, ranges[k][0]), max(v, ranges[k][1])) if k in ranges else (v, v) for k, v in values.items()}


# Go-Explore's random exploration repeats the previous action most of the time, so it makes sustained moves (a full
# jump, a run across a room) instead of jittering in place. Each try lowers it by a random amount up to GAME.repeat_spread, so
# some tries jitter: tapping a button many times in a row (firing several shots) is near impossible with long holds.
# A share of tries runs GAME.long_try_factor times longer: pauses (an item jingle, a door) can outlast a normal try, and a
# try that ends inside one finds nothing new, so the lineage would stop there.
_seen = None  # per worker process: each memory byte's values this worker has seen (see brings)
# Per worker process: rooms where a try ended ignoring input and the game listened again (an elevator, a jingle): beaten
# isn't checked there again. Checking every quiet try end cost 27-36% of the time from saves near an elevator or a pickup.
_waits_end = set()
# A step changing more bytes than this is play, not a frozen game: only quieter steps are probed (see frozen).
PROBE_FRAMES = 2 * GAME.frozen_steps * FRAMES_PER_STEP  # what one probe_input costs
NOTHING_SEEN = (0, 0)  # a value of 0 brings nothing: gen13's 1392 = 0 (a byte back at 0 when its freeze ended) was "acquired"


def brings(value, seen):
    """Whether a byte's value (or an array's, elementwise) is new beside its earlier values, seen = (their bits OR'd,
    the highest): higher, or holding a bit none had. Metroid's items are bits of one byte, so the Bombs (16 -> 17) on a
    lineage without the Long Beam (20) is lower than the highest yet a pickup."""
    bits, highest = seen
    return (value > highest) | ((value & ~bits) != 0)


def seeing(seen, value):
    """seen (see brings) after value."""
    bits, highest = seen
    return bits | value, np.maximum(highest, value)


def noted(seen, byte, value):
    """Whether value is new for byte beside seen ({byte: see brings}); seen notes it either way."""
    new = brings(value, seen.get(byte, NOTHING_SEEN))
    seen[byte] = seeing(seen.get(byte, NOTHING_SEEN), value)
    return bool(new)


def anchored(anchors, look, origin):
    """Adopts a sighting of look at origin into anchors ({look: origin}): first sighting wins, and one more than a screen
    from it (or found ambiguous elsewhere: None) makes the look ambiguous for good. Returns the entry to log, or None."""
    if look not in anchors:
        adopted = origin
    elif anchors[look] is not None and (origin is None or not within_a_screen(anchors[look], origin)):
        adopted = None
    else:
        return None
    anchors[look] = adopted
    return look, adopted


def watched_freeze(waiting, frozen_since, frozen_at, step, frozen_now, candidates, memory):
    """
    A quiet step's probe while bytes rose (candidates): (waiting, frozen_since, frozen_at, acquired). Frozen: they wait
    for the freeze to end, from its start (frozen_since). Not frozen: the game listens, so what waited is decided now,
    by how long the freeze lasted. Before, such a probe decided nothing, so a short junk freeze (gen13's 1382 = 7) could
    stay waiting into the next pickup's freeze and pass as long, keying a chain on the junk save. (The listen probe in
    explore, every GAME.listen_every steps of a freeze, also keeps frozen_at current.)
    """
    acquired = []
    if waiting and not frozen_now:
        acquired = [(b, v) for b, v in waiting if memory[b] == v and step - frozen_since >= GAME.long_freeze]
        waiting = []
    if frozen_now:
        frozen_since = frozen_since if waiting else step
        waiting = waiting + [(int(b), int(memory[b])) for b in candidates]
        frozen_at = step
    return waiting, frozen_since, frozen_at, acquired


def picture_key(emulator, state, memory):
    """What is on screen: the visible background and the sprites."""
    return screen_look(emulator.nametable(state), emulator.scroll(state)), sprite_look(memory)


def unresponsive(emulator, state, buttons):
    """Whether no direction, A or B (alone or together) makes the picture differ from pressing nothing, over a probe's
    steps: a title, a menu waiting for START, a pause. SELECT is left out with START: menus move their cursor with it."""
    def after(button):
        emulator.load(state)
        for _ in range(GAME.frozen_steps):
            emulator.run(button, FRAMES_PER_STEP)
        return picture_key(emulator, emulator.save(), emulator.view(emulator.save()))
    idle = after(0)
    moved = any(after(b) != idle for b in buttons if b and not b & (button_mask("SELECT") | button_mask("START")))
    emulator.load(state)
    return not moved


def presses_start(idle_steps, waiting, frozen_for):
    """Whether a try presses START: after GAME.idle_steps of the game waiting, but not during a freeze that may be a pickup's
    jingle (waiting: bytes that rose in it) until it has lasted GAME.listen_steps: a jingle freezes 54-56 steps, past GAME.idle_steps
    (30) and GAME.long_freeze (32), and START there cut it short. A game over waits for START however long, so it still comes."""
    return idle_steps >= GAME.idle_steps and (not waiting or frozen_for >= GAME.listen_steps)


def probe_input(emulator, state, steps=GAME.frozen_steps):
    """(how many memory bytes two different steps-step inputs leave apart, whether the picture moved) from state;
    puts the emulator back."""
    ends, scrolls = [], []
    for buttons in (button_mask("RIGHT"), button_mask("LEFT", "A")):
        emulator.load(state)
        for _ in range(steps):
            emulator.run(buttons, FRAMES_PER_STEP)
        ends.append(emulator.memory().copy())
        scrolls.append(emulator.scroll(emulator.save()))
    emulator.load(state)
    return int(np.count_nonzero(ends[0] != ends[1])), not (scrolls[0] == scrolls[1] == emulator.scroll(state))


def frozen(emulator, state):
    """Whether the game ignores input at state and holds the picture still (an item's jingle: 2 bytes apart; play:
    44-469; FINDINGS, Dec 5). A door's scroll also ignores input, but moves the picture."""
    apart, moved = probe_input(emulator, state)
    return apart <= GAME.frozen_diff and not moved


def listens_again(emulator, state):
    """The steps the game, left alone from state, takes to listen to input again (None: not within GAME.listen_steps); and
    the frames that took."""
    emulator.load(state)
    for k in range(GAME.listen_every, GAME.listen_steps + 1, GAME.listen_every):
        for _ in range(GAME.listen_every):
            emulator.run(0, FRAMES_PER_STEP)
        if not frozen(emulator, emulator.save()):
            return k, k * FRAMES_PER_STEP + k // GAME.listen_every * PROBE_FRAMES
    return None, GAME.listen_steps * FRAMES_PER_STEP + GAME.listen_steps // GAME.listen_every * PROBE_FRAMES


BEATEN = ("beaten",)  # the place of a try's last save when the game was beaten (beaten): the run's goal


def beaten(emulator, state):
    """(whether the game is beaten at state, the frames that took): for GAME.beaten_steps steps no button changes
    anything (the directions, nor START pressed every GAME.start_every steps), and the game goes on by itself all the
    while (moves_by_itself). Every other wait (a door, an elevator, a jingle, a game over's continue) listens sooner; a
    game that takes START (a pause) is being played, even where the directions do nothing for good; a game that hangs
    ignores every button too, and is over without being beaten."""
    frames = 0
    emulator.load(state)
    for k in range(0, GAME.beaten_steps + 1, GAME.start_every):
        here = emulator.save()
        apart, _ = probe_input(emulator, here)
        frames += PROBE_FRAMES
        if apart > GAME.frozen_diff:
            return False, frames
        if k == GAME.beaten_steps:
            break
        ends = []
        for first in (0, button_mask("START")):
            emulator.load(here)
            emulator.run(first, FRAMES_PER_STEP)
            for _ in range(GAME.start_every - 1):
                emulator.run(0, FRAMES_PER_STEP)
            ends.append(emulator.memory().copy())
        frames += 2 * GAME.start_every * FRAMES_PER_STEP
        if np.count_nonzero(ends[0] != ends[1]) > GAME.frozen_diff:
            return False, frames
    return moves_by_itself(emulator, state, GAME.beaten_steps), frames + GAME.beaten_steps * FRAMES_PER_STEP


def moves_by_itself(emulator, state, steps):
    """Whether the game, left alone from state for steps steps, ends with its memory more than GAME.frozen_diff bytes
    from where it started and another picture."""
    emulator.load(state)
    memory = emulator.memory().copy()
    emulator.run(0, 1, picture=True)
    picture = emulator.picture()
    emulator.run(0, steps * FRAMES_PER_STEP - 1, picture=True)
    return bool(np.count_nonzero(emulator.memory() != memory) > GAME.frozen_diff and not np.array_equal(emulator.picture(), picture))


def style_values(style):
    """A style as floats. Stored as float16 bytes: a tuple of ~70 Python floats per save was 1.4 GB of a 1M-save archive
    (every try mutates its style, so none are shared); older checkpoints hold tuples."""
    return np.frombuffer(style, np.float16).astype(float) if isinstance(style, bytes) else np.asarray(style, float)


class Pickups:
    """
    A try's acquisitions (an item, a tank): a byte new beside anything its worker has seen (brings) while the game ignores
    input (its jingle) for GAME.long_freeze steps or more, holding once the game listens again by itself (waiting: until
    then). Probes cost frames, counted in probe_frames.
    """

    def __init__(self, memory):
        global _seen
        _seen = (memory.copy(), memory.copy()) if _seen is None else seeing(_seen, memory)
        self.acquired, self.waiting, self.frozen_at, self.frozen_since, self.probe_frames, self.rose = [], [], 0, 0, 0, []

    def step(self, emulator, state, step, changed, fresh, memory):
        """A step whose changed bytes are changed (fresh: those to judge, all of them on the first step)."""
        # A pickup's own steps are loud (83-131 bytes changed, two steps at the missiles'): the freeze shows after.
        now = memory[fresh]
        self.rose = self.rose[1 - GAME.rise_steps:] + [fresh[brings(now, (_seen[0][fresh], _seen[1][fresh]))]]
        candidates = np.unique(np.concatenate(self.rose))
        if len(candidates) and len(changed) <= GAME.quiet_changes:
            self.probe_frames += PROBE_FRAMES
            self.waiting, self.frozen_since, self.frozen_at, heard = watched_freeze(
                self.waiting, self.frozen_since, self.frozen_at, step, frozen(emulator, state), candidates, memory)
            self.acquired += heard
            self.rose = []
        elif self.waiting and step - self.frozen_at >= GAME.listen_every:
            self.probe_frames += PROBE_FRAMES
            if frozen(emulator, state):
                self.frozen_at = step  # still watched (see watched_freeze)
            else:
                self.acquired += [(b, v) for b, v in self.waiting if memory[b] == v and step - self.frozen_since >= GAME.long_freeze]
                self.waiting = []

    def saw(self, fresh, memory):
        """Notes fresh's values as seen by this worker."""
        now = memory[fresh]
        _seen[0][fresh] |= now
        _seen[1][fresh] = np.maximum(_seen[1][fresh], now)

    def end(self, emulator, state, step):
        """The try ended at step: one that ended frozen waits for the game to listen again."""
        if self.waiting:
            idled, frames = listens_again(emulator, state)
            self.probe_frames += frames
            long = idled is not None and step + idled - self.frozen_since >= GAME.long_freeze
            self.acquired += [(b, v) for b, v in self.waiting if long and emulator.memory()[b] == v]


class ItemsInPlay:
    """
    An item byte changes only when something is picked up, and a pickup freezes the game within GAME.rise_steps: an item
    byte that changes with no freeze after (a clock, a list that also records other events) is reported (in_play) and
    leaves the list (hoard.item_bytes).
    """

    def __init__(self, hoard_list):
        self.indices = np.array(hoard.items_listed(hoard_list), np.int64)
        self.unexplained, self.in_play, self.probe_frames = {}, set(), 0  # item byte -> step it changed with no freeze seen since

    def step(self, emulator, state, step, changed):
        if not len(self.indices):
            return
        self.unexplained |= {int(b): step for b in np.intersect1d(changed, self.indices) if int(b) not in self.in_play}
        if self.unexplained:
            self.probe_frames += PROBE_FRAMES
            if frozen(emulator, state):
                self.unexplained = {}
            self.in_play |= {b for b, at in self.unexplained.items() if step - at >= GAME.rise_steps}
            self.unexplained = {b: at for b, at in self.unexplained.items() if b not in self.in_play}


def beaten_at_end(emulator, state, room, changed, died):
    """(whether a try's last step beat the game, the frames that took): checked on a quiet last step (maybe ignoring
    input for good), but not again in a room where a try ended waiting before (_waits_end)."""
    if changed is None or len(changed) > GAME.quiet_changes or room in _waits_end:
        return False, 0
    won, frames = beaten(emulator, state)
    if not won and frames > PROBE_FRAMES and not died:  # a death's freeze isn't the room's: the escape shaft kills often
        _waits_end.add(room)
    return won, frames


def explore(emulator, rng, settings, known, start, start_state, start_path_length, start_place, start_position=None, start_style=None, anchors=None):
    """known: the archive's kept visits per place (shared_places.Known)."""
    died = False
    emulator.load(start_state)
    pickups, items = Pickups(emulator.memory(start_state)), ItemsInPlay(settings.hoard_list)
    lost_at, respawned_at = None, None  # where the try was when it went lost; the step a known look re-placed it far away
    start_memory = emulator.memory(start_state)
    watched = watching({}, GAME.watch(start_memory))
    unmet = {name: test for name, test in GAME.milestones.items() if not test(start_memory)}  # met already: not this try's
    holding, blips = {}, {}  # milestone -> (the step since which it holds, the state then); -> most steps it held then broke
    changed = None
    found, gaps = {}, []
    found_places = set()
    previous_memory = None
    runs = Runs(room_of(start_place), len(emulator.memory(start_state))) if settings.fight_progress else None
    buttons = actions(True)
    # Inherited styles: each try presses buttons with its start save's odds, mutated a little; what it finds inherits
    # them. Lineages whose style pays (e.g. rarely spending what they carry) spread by selection.
    if settings.plain_tries:
        choices = len(actions(False)) - 1  # the plain buttons come first in actions(True); START, last in both, is left out
        style = np.zeros(choices)
    else:
        choices = len(buttons) - 1  # START is kept for screens nothing else moves (unresponsive)
        inherited = np.zeros(choices) if start_style is None else np.resize(style_values(start_style), choices)
        style = inherited + rng.normal(0, GAME.style_mutation, choices)
    odds = np.exp(style - style.max())
    odds /= odds.sum()
    action = rng.choice(choices, p=odds)
    stale = 0
    idle_steps = 0
    # START waits for a game no direction, A or B has moved for GAME.listen_steps (a title, a menu, a pause; an intro or a
    # jingle ends sooner by itself), probed at still pictures every GAME.listen_every steps.
    previous_picture = unmoved_since = None
    next_probe, start_next = 0, False
    settling = still = 0
    # The camera and the player on screen: the step before (rest), and before the camera's latest move from a stop
    # (move_from); and the look at the last stop. A flip that shows the screen it left is a loop (Zelda's Lost Woods).
    rest = move_from = left_look = None
    loops = 0
    started, probe_frames_start = 0, 0  # START presses at unresponsive pictures, and their probes' frames
    lost = False  # since the game waited, until a known look places the try (see recognise)
    new_anchors = {}
    anchors = {} if anchors is None else anchors
    previous_scroll = emulator.scroll(start_state)
    assert start_position is not None or settings.place_grain == 1, "only a BLOCK-wide place stands for an exact position (--place-grain)"
    position = start_position if start_position is not None else travelled(start_place, previous_scroll)
    pressed = bytearray()
    if settings.plain_tries:
        repeat_probability, length = GAME.repeat_probability - GAME.repeat_spread, settings.steps_per_segment
    else:
        repeat_probability = GAME.repeat_probability - rng.random() * GAME.repeat_spread
        length = settings.steps_per_segment * (GAME.long_try_factor if rng.random() < GAME.long_try_share else 1)
    for step in range(length):
        if rng.random() > repeat_probability:
            action = rng.choice(choices, p=odds)
        press = len(buttons) - 1 if start_next or presses_start(idle_steps, pickups.waiting, step - pickups.frozen_since) else action
        start_next = False  # START: see the idle check below
        if press != action and not lost:
            lost_at = position
        lost = lost or press != action
        pickups.waiting = pickups.waiting if press == action else []
        idle_steps = 0 if press != action else idle_steps
        emulator.run(buttons[press], FRAMES_PER_STEP)
        pressed.append(press)
        state = emulator.save()
        memory = emulator.view(state)
        full_memory = emulator.memory(state)
        if previous_memory is not None:
            # Only changed bytes: an unchanged byte holds a value already seen, and most steps change a few dozen of ~10K.
            changed_before, changed = changed, np.flatnonzero(full_memory != previous_memory)
            # The game is waiting (a game-over or title screen) when exactly the same bytes (its timers) change step
            # after step; in play the set keeps shifting. START is what such screens wait for, and in Metroid a game
            # over's continue was the only way out of Ridley's lair for the lineages that beat him.
            idle_steps = idle_steps + 1 if changed_before is not None and len(changed) == len(changed_before) and (changed == changed_before).all() else 0
            fresh = changed if changed_before is not None else np.arange(len(full_memory))  # the first step's bytes all count
            pickups.step(emulator, state, step, changed, fresh, full_memory)
            items.step(emulator, state, step, changed)
            pickups.saw(fresh, full_memory)
        if runs is not None and changed is not None:
            went_down = full_memory[changed] < previous_memory[changed]
        previous_memory = full_memory
        picture = picture_key(emulator, state, memory)
        if picture == previous_picture and step >= next_probe and not pickups.waiting:
            next_probe = step + GAME.listen_every
            unmoved = unresponsive(emulator, state, actions(False))
            probe_frames_start += len(actions(False)) * GAME.frozen_steps * FRAMES_PER_STEP
            unmoved_since = (step if unmoved_since is None else unmoved_since) if unmoved else None
            start_next = unmoved and step - unmoved_since >= GAME.listen_steps
            unmoved_since = None if start_next else unmoved_since
            started += start_next
        previous_picture = picture
        watched = watching(watched, GAME.watch(full_memory))
        for name, test in unmet.items():
            if test(full_memory):
                holding.setdefault(name, (step, state))
            elif name in holding:
                blips[name] = max(blips.get(name, 0), step - holding.pop(name)[0])
        # Tries play on through a game over: dying can be a strategy (a continue refills energy and keeps items).
        died = died or GAME.game_over(memory)
        scroll = emulator.scroll(state)
        position = moved(position, previous_scroll, scroll, BLOCK)
        was_still, still = still, still + 1 if scroll == previous_scroll else 0
        on_screen = tuple(w - p for w, p in zip(world_position(position, scroll, memory, settings), position)) if settings.player_bytes else (0, 0)
        move_from = rest if not still and was_still >= GAME.settle_steps else move_from
        rest = (position, on_screen)
        camera_move = (0, 0) if move_from is None else tuple(p - q for p, q in zip(position, move_from[0]))
        flipping = move_from is not None and flipped(camera_move, tuple(o - q for o, q in zip(on_screen, move_from[1])))
        settled = False
        if room_load(previous_scroll, scroll):
            settling = GAME.settle_steps
        elif settling:
            settling -= 1
            settled = not settling
        if settled or (still == GAME.settle_steps and not settling):
            was_lost = lost
            look = screen_look(emulator.nametable(state), scroll)
            if flipping and look == left_look:
                position, loops = tuple(p - m for p, m in zip(position, camera_move)), loops + 1
            left_look, move_from, flipping = look, None, False
            position, lost = recognise(anchors, new_anchors, look, position, scroll, settled, lost)
            # Re-placed more than a screen from where it went lost: a respawn (a game over resumes at the area's
            # entrance). A door or an item's jingle is re-placed at or next to the same spot.
            if was_lost and not lost and lost_at is not None and respawned_at is None and not within_a_screen(lost_at, position):
                respawned_at = step
        unsure = settling or lost or flipping  # no save is kept between a jump and its settle, through a flip to its stop, or while the try is lost
        previous_scroll = scroll
        held = GAME.holdings(memory, settings)
        place = place_of(GAME.place(position, scroll, memory, settings), held, settings)
        held = hoard.placed(held, memory, room_of(place), settings.hoard_list)
        room = ("room",) + place[1:3]
        if runs is not None and changed is not None:
            runs.step(room_of(place), lost, changed, went_down)
        length = start_path_length + step + 1
        new = place not in known and place not in found_places
        alike = GAME.copy_kind(memory, settings)
        if not unsure and keep_unless_beaten(found, known, place, alike, (state, length, held, tuple(position))):
            found_places.add(place)
        if new:
            gaps.append(stale + 1)
            stale = 0
        else:
            stale += 1
    pickups.end(emulator, state, step)
    won, frames = beaten_at_end(emulator, state, room if changed is not None else None, changed, died)
    if won:
        found[BEATEN, GAME.copy_kind(emulator.view(state), settings)] = [(state, start_path_length + step + 1, holdings_at(emulator.view(state), BEATEN, settings), tuple(position))]
    probe_frames = pickups.probe_frames + items.probe_frames + frames + probe_frames_start
    segment = Segment(start, found, (step + 1) * FRAMES_PER_STEP + probe_frames, gaps, bytes(pressed), zlib.crc32(start_state),
                      died, np.asarray(style, np.float16).tobytes())
    segment.anchors = new_anchors
    segment.acquired = pickups.acquired
    segment.respawned_at = respawned_at
    segment.loops = loops
    segment.starts = started
    # A value that held still all try was already seen by the try that kept its start save.
    segment.watched = {name: (low, high) for name, (low, high) in watched.items() if low != high}
    segment.in_play = sorted(items.in_play)
    segment.runs = None if runs is None else runs.found()
    segment.milestones = {name: (since, at, step - since + 1) for name, (since, at) in holding.items()}
    segment.blips = blips
    return segment


def keep_unless_beaten(found, known, place, alike, find):
    """A try keeps find (state, length, held, position) of kind alike at place unless a save the archive knows there, or
    one the try already kept there, beats it; it drops the ones it kept there that find beats, as the archive would
    (keep.kept). Whether it kept it."""
    visit = Visit(find[2], find[1], alike)
    mine = found.get((place, alike), [])
    if any(beats(rival, visit) for rival in known.get(place, []) + [Visit(f[2], f[1], alike) for f in mine]):
        return False
    found[place, alike] = [f for f in mine if not beats(visit, Visit(f[2], f[1], alike))] + [find]
    return True


def worker(connection, settings, seed, index):
    """
    Explores from the saves the main process sends. States travel raw both ways (the main process packs only the
    finds it keeps: states.py), and each find arrives already described (its look): reading them in the main process
    took a third of its time on a big archive while the workers waited.
    """
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    rng = np.random.default_rng([seed, index])  # by worker index, not pid, so a run can be reproduced exactly
    known = shared_places.Known()
    anchors = {}  # look -> origin, shared through the main process (Archive.anchors)
    # A reader thread takes tasks off the pipe as they arrive: with go_explore's PREFETCH the main process sends the next task
    # while this worker sends back a result, and two big messages crossing on a pipe deadlocked them.
    tasks = queue.SimpleQueue()

    def read_tasks():
        # The main process gone (killed, not closed) ends the worker too: waiting forever on a dead pipe left ~60
        # orphaned workers holding 30 GB on the unit (Dec 4).
        try:
            while (task := connection.recv()) is not None:
                tasks.put(task)
        except (EOFError, OSError):
            pass
        tasks.put(None)
    threading.Thread(target=read_tasks, daemon=True).start()
    # EXPLORER_PROFILE=<file>: worker 0 profiles itself, saving every 100 tasks (workers are killed, never exit cleanly).
    profile = cProfile.Profile() if os.environ.get("EXPLORER_PROFILE") and index == 0 else None
    done = 0
    while (task := tasks.get()) is not None:
        if profile:
            profile.enable()
            done += 1
        start, start_state, start_path_length, start_place, start_position, start_style, snapshot, updates, hoard_list, anchor_updates = task
        settings = dataclasses.replace(settings, hoard_list=hoard_list)
        if snapshot:  # the archive's log so far (shared_places), and from now on only what follows it
            known = shared_places.Known(snapshot)
        for place, visit in updates:
            known.add(place, visit)
        for look, origin in anchor_updates:
            anchors[look] = origin  # the main process's choice wins over this worker's own first sighting
        segment = explore(emulator, rng, settings, known, start, start_state, start_path_length, start_place, start_position, start_style, anchors)
        segment.hoard_list = settings.hoard_list
        segment.candidates = [(key, (state, length, held, position, sprite_look(emulator.view(state))))
                         for key, finds in segment.candidates.items() for state, length, held, position in finds]
        if profile:
            profile.disable()
            if done % 100 == 0:
                profile.dump_stats(os.environ["EXPLORER_PROFILE"])
        connection.send(segment)


UPDATES_PER_TASK = 50_000
SNAPSHOTS = "explorer-known"  # shared_places folders: <this>-<main process pid>-...


class Explorers:
    def __init__(self, count, settings, seed):
        context = get_context("spawn")
        pipes = [context.Pipe() for _ in range(count)]
        self._connections = [main_end for main_end, _ in pipes]
        self._processes = [context.Process(target=worker, args=(worker_end, settings, seed, index), daemon=True)
                           for index, (_, worker_end) in enumerate(pipes)]
        for process in self._processes:
            process.start()
        self._updates_sent = [0] * count
        self._anchors_sent = [0] * count
        self.count = count
        self.hoard_list = settings.hoard_list
        shared_places.remove_orphans(SNAPSHOTS)
        atexit.register(self._remove_snapshots)  # /dev/shm is memory: an explorer stopped mid-chunk mustn't leave them
        self._snapshots, self._unshared = {}, [False] * count  # snapshot number -> path
        self._shared_log = None  # the log list the newest snapshot is of
        # Per worker: the snapshot it holds, and the one it will hold after each task it was sent. A snapshot goes once
        # every worker holds a newer one: a worker still starting up may not have opened the one before.
        self._holding, self._after_task = [0] * count, [deque() for _ in range(count)]

    def spare(self):
        """A process pool as big as this one, for emulation the main process waits on while the workers sit idle. Its
        processes start at its first task."""
        return ProcessPoolExecutor(self.count, mp_context=get_context("spawn"))

    def relearned(self, hoard_list, updates):
        """Workers hoard hoard_list from their next task on, with a snapshot of the rebuilt log updates. Written now, not
        at the next send: a relist's wait (go_explore.relist_progress) is its own cost, and the snapshot is most of it."""
        self.hoard_list = hoard_list
        self._share(updates)

    def _share(self, updates):
        """The log so far as the workers' shared snapshot: each takes it with its next task, then only what follows."""
        number = max(self._snapshots, default=0) + 1
        self._snapshots[number] = shared_places.write(updates, f"{SNAPSHOTS}-{os.getpid()}-{id(self)}-{number}")
        self._updates_sent = [len(updates)] * self.count
        self._unshared, self._shared_log = [True] * self.count, updates

    def send(self, worker_index, start, start_state, start_path_length, start_place, start_position, start_style, updates, anchor_log=()):
        """
        updates is the main process's append-only log of (place, Visit) updates: shared with the workers as a
        snapshot (shared_places), and what follows it UPDATES_PER_TASK at a time. A rebuilt log is a new list
        (Archive.restart_worker_log): it goes as a new snapshot.
        """
        if updates is not self._shared_log:
            self._share(updates)
        newest = max(self._snapshots)
        snapshot = self._snapshots[newest] if self._unshared[worker_index] else None
        self._unshared[worker_index] = False
        queued = self._after_task[worker_index]
        queued.append(newest if snapshot else queued[-1] if queued else self._holding[worker_index])
        sent = self._updates_sent[worker_index]
        batch = updates[sent:sent + UPDATES_PER_TASK]
        anchors = anchor_log[self._anchors_sent[worker_index]:]
        self._connections[worker_index].send((start, start_state, start_path_length, start_place, start_position, start_style, snapshot, batch,
                                              self.hoard_list, anchors))
        self._updates_sent[worker_index] = sent + len(batch)
        self._anchors_sent[worker_index] += len(anchors)

    def _done(self, worker_index):
        self._holding[worker_index] = self._after_task[worker_index].popleft()
        for number in [n for n in self._snapshots if n < min(self._holding)]:
            shared_places.remove(self._snapshots.pop(number))

    def finished(self):
        """Blocks until at least one worker is done. Returns [(worker index, Segment)]."""
        ready = wait(self._connections)
        results = [(self._connections.index(connection), connection.recv()) for connection in ready]
        for worker_index, _ in results:
            self._done(worker_index)
        return results

    def pids(self):
        return [process.pid for process in self._processes]

    def close(self):
        """Ends the workers at once: their unfinished tries are thrown away, and waiting for each to finish cost
        about a minute per run."""
        for process in self._processes:
            process.terminate()
        for process in self._processes:
            process.join()
        self._remove_snapshots()
        atexit.unregister(self._remove_snapshots)  # registered, a closed Explorers stayed alive with its workers' pipes
        for connection in self._connections:
            connection.close()

    def _remove_snapshots(self):
        for path in self._snapshots.values():
            shared_places.remove(path)
        self._snapshots.clear()
