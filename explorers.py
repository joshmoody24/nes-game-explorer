"""
Worker processes that press random buttons from saved states, one emulator each.

Each worker knows the archive's places and the visits kept at each, so it can send back only states that are new or
better. The main process keeps an append-only log of (place, visit) updates: workers share a snapshot of it
(shared_places) and are sent what follows.
"""

import atexit
import dataclasses
from collections import deque
import json
import cProfile
import functools
import os
import queue
import threading
import zlib
from pathlib import Path
from dataclasses import dataclass
from multiprocessing import get_context
from multiprocessing.connection import wait

import numpy as np

from controls import FRAMES_PER_STEP, actions, pickable
from emulator import Emulator, button_mask
import hoard
import learned_places
import shared_places

import game
from metroid import KRAID_STATUE, at, kraid_hp  # grading only (the per-try Kraid measurement): analyses, never steers
from looks import screen_look
from places import SCREEN, owned, room_of
from progress import Progress

KRAID_STATUE_INDEX = at(KRAID_STATUE)  # explore has a local called at

GAME = game.current()
ROM = GAME.rom
PROGRESS_SAMPLE_EVERY = 25


@dataclass(frozen=True)
class Settings:
    steps_per_segment: int = 50
    hold_bytes: str = ""  # a run holding a haul (go_explore --hold): its bytes, comma-separated; a try notes their drops and door crossings (DoorWatch)
    macros: str = ""  # a JSON file of mined macros (see mine_macros.py); empty is off
    # Hoarding: comma-separated memory indices (memory() numbering, optionally "index:scale") of things random
    # play spends. Each place keeps every visit that no other visit beats on all of them (see beats), so
    # nothing is traded for anything else; a state holding more can become one holding less, not back. Empty
    # keeps just the shortest path.
    keep_more: str = ""  # relearned from the archive as the run goes (go_explore.relearn_keep, hoard.py)
    # What a place is, one of:
    # "screen:W,H,D[,N]", the picture shrunk to W x H cells of D gray levels (Go-Explore's domain-agnostic cell),
    # together with the N different cells seen before it: look-alike screens are told apart by where play came from.
    # "scroll:B": dead reckoning. The camera's moves (hardware scroll, see Emulator.scroll) added up since the start,
    # in B-pixel blocks; B must divide 32 so a place plus the current scroll pins down the exact position again.
    # "scroll:B,P" adds where the player is on screen: the controller-driven bytes (player_bytes) in steps of P.
    place_scheme: str = "scroll:16,32"
    # memory() indices of the player's position, comma-separated; go_explore fills it in (see contingency.py).
    player_bytes: str = ""
    player_per_axis: int = 1  # how many controller-driven bytes per direction contingency picks (copies add places)
    player_y_screen: bool = False  # the height byte is a screen y even when the x byte counts on the background (go_explore checks)
    player_x_scrolled: bool = False  # the x byte counts on the background, so screen x = x byte - scroll x (go_explore checks)
    # One measurement per axis: place position = the player's world position (dead-reckoned camera + the player's offset
    # on screen), with no separate player part, so the camera and a player byte never count the same move twice.
    player_world: bool = True
    # Learned inventory (checks/learn_inventory.py, once per game from earlier runs' saves): these bytes' values join
    # every place. Comma-separated memory() indices; empty is off.
    inventory_bytes: str = ""
    item_bytes: str = ""  # "byte=value at the run's start[/counter step],..." (go_explore.items_with), relearned as the run goes: see item_part


def screen_cell(gray, width, height, levels):
    """gray (brightness 0-1, see Emulator.gray) averaged over a width x height grid, each cell cut to levels steps."""
    rows, columns = gray.shape[0] // height, gray.shape[1] // width
    small = gray[:rows * height, :columns * width].reshape(height, rows, width, columns).mean(axis=(1, 3))
    return np.minimum(small * levels, levels - 1).astype(np.uint8).tobytes()


def screen_scheme(settings):
    """(width, height, levels, cells of context, step of the camera's move since the last room load; 0: none) of a screen
    place scheme."""
    width, height, levels, *rest = (int(v) for v in settings.place_scheme.removeprefix("screen:").split(","))
    rest += [0] * (2 - len(rest))
    return width, height, levels, rest[0], rest[1]


def screen_place(history, gray, settings):
    """A screen place, and the history of different cells it extends (see Settings.place_scheme)."""
    width, height, levels, context, _ = screen_scheme(settings)
    cell = screen_cell(gray, width, height, levels)
    history = history if history and history[-1] == cell else (history + (cell,))[-(context + 1):]
    return ("screen", history), history


def learned_model(settings):
    """The model file of a learned place scheme ("learned:<file>"), else None."""
    return settings.place_scheme.removeprefix("learned:") if settings.place_scheme.startswith("learned:") else None


def uses_picture(settings):
    model = learned_model(settings)
    return settings.place_scheme.startswith("screen:") or (model is not None and not learned_places.reads_ram(model))


def picture_place(history, gray, settings):
    """The place of the drawn picture (and the history a screen scheme extends)."""
    if settings.place_scheme.startswith("learned:"):
        return learned_places.place(gray, settings.place_scheme.removeprefix("learned:")), history
    return screen_place(history, gray, settings)


SCREEN_SIZE = (256, 240)  # px of one name table
SCROLL_RANGE = tuple(2 * s for s in SCREEN_SIZE)  # the picture chip scrolls over two name tables each way


@functools.cache  # Settings is frozen: parsed once, not every step
def scroll_block(settings):
    return int(settings.place_scheme.removeprefix("scroll:").split(",")[0])


@functools.cache
def player_step(settings):
    """P of a "scroll:B,P" scheme, or 0 when places don't include the player."""
    parts = settings.place_scheme.removeprefix("scroll:").split(",")
    return int(parts[1]) if len(parts) > 1 else 0


def player_values(memory, settings):
    return tuple(int(memory[int(b)]) for b in settings.player_bytes.split(",") if b)


def world_position(camera, scroll, memory, settings):
    """The player's position in the world: the dead-reckoned camera plus where the player is on screen."""
    on_screen = [int(memory[int(b)]) for b in settings.player_bytes.split(",") if b][:2]
    if settings.player_x_scrolled:
        scrolled = [True, not settings.player_y_screen]
        on_screen = [(v - s) % r if on else v for v, s, r, on in zip(on_screen, scroll, SCREEN_SIZE, scrolled)]
    return tuple(c + o for c, o in zip(camera, on_screen + [0] * (2 - len(on_screen))))


def player_part(values, settings):
    step = player_step(settings)
    return tuple(v // step for v in values) if step else ()


def travelled(start_place, scroll, settings):
    """Where dead reckoning starts a try: the exact position its start place stands for (see Settings.place_scheme)."""
    if start_place[0] != "scroll":
        return scroll
    block = scroll_block(settings)
    return tuple(b * block + s % block for b, s in zip(start_place[3:5], scroll))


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


def scroll_place(position, settings):
    """("scroll", screen x, screen y, cell x, cell y): the screen (SCREEN px) is the room that records, room order and
    focused chunks count in; deleting grid levels once dropped it, and every 16 px cell counted as a room."""
    block = scroll_block(settings)
    return ("scroll",) + tuple(p // SCREEN for p in position) + tuple(p // block for p in position)


def inventory_part(memory, settings):
    """The inventory bytes' values (Settings.inventory_bytes) a scroll place ends with."""
    return tuple(int(memory[int(b)]) for b in settings.inventory_bytes.split(",") if b)


@functools.lru_cache(maxsize=8)
def _item_list(item_bytes):
    """((byte, start value, counter step), ...) of an item list's text (go_explore.relearn_items)."""
    fields = ((b, *rest.partition("/")[::2]) for b, _, rest in (e.partition("=") for e in item_bytes.split(",") if e))
    return tuple((int(b), int(start), int(step or 0)) for b, start, step in fields)


def item_part(memory, settings):
    """(("items", (byte, value), ...),): the item bytes' current values where they differ from the run's start (so a byte
    joining the list doesn't rename every save without it). Part of every scroll place and its room: a new item makes the
    old map new again for the lineage holding it (Josh: re-exploring the whole map after an upgrade is a good idea; the
    item-rooms race, FINDINGS "Recontextualization race, power-on"), and saves with different items are never compared."""
    return (("items",) + tuple((b, owned(int(memory[b]), step)) for b, start, step in _item_list(settings.item_bytes) if int(memory[b]) != start),)


def place_width(emulator, state, settings):
    """How long explore()'s scroll places are from state. Not place_of_state's: under player_world it still adds the
    player part (so the run's start save has a place of its own length)."""
    values = () if settings.player_world else player_values(emulator.view(state), settings)
    return len(scroll_place((0, 0), settings) + player_part(values, settings) + inventory_part(emulator.memory(state), settings)
               + item_part(emulator.memory(state), settings))


def place_of_state(emulator, state, settings):
    """The place of a stored state with no history; a screen scheme draws one more frame from it to see the picture."""
    if settings.place_scheme.startswith("scroll:"):
        return (scroll_place(emulator.scroll(state), settings) + player_part(player_values(emulator.view(state), settings), settings)
                + inventory_part(emulator.memory(state), settings) + item_part(emulator.memory(state), settings))
    if learned_model(settings) and not uses_picture(settings):
        return learned_places.ram_place(emulator.memory(state), learned_model(settings))
    emulator.load(state)
    emulator.run(0, 1, picture=True)
    return picture_place((), emulator.gray(), settings)[0]


@dataclass
class Segment:
    """What one stretch of random buttons found: {place: (state, path length from the start, supplies)} for
    places that were new, or reached by a visit no kept visit beats (see beats)."""
    start: int  # archive index it started from
    found: dict
    progress: Progress
    frames: int
    gaps: list  # for each new place, steps since the previous new place (or since the segment began)
    actions: bytes  # index into controls.actions(True) for every step, so it can be replayed exactly
    start_checksum: int  # zlib.crc32 of the start state; a replay is only valid from a state that matches
    died: bool = False  # ended in game over
    style: bytes = None  # the button odds (log weights, float16) this try used; what it found inherits them
    keep_more: str = ""  # the hoarded bytes its supplies follow (the main process may have relearned since)
    anchors: dict = None  # looks first seen on this try, or found ambiguous: look -> origin (position minus scroll) or None (see recognise)
    respawned_at: int = None  # the step a respawn re-placed this try (see explore), or None
    acquired: list = None  # (byte, value): bytes that rose past this worker's highest in a freeze the game left by itself (see explore)
    kraid_low: int = None  # grading only: the lowest real Kraid HP the try saw (metroid.kraid_hp), or None; kept saves lose damaged Kraids
    kraid_killed: bool = False  # grading only: Kraid's statue byte ($687B & 3) was set at some step
    door_steps: list = None  # the steps at which a door crossing ended (DoorWatch)
    drop_steps: list = None  # the steps at which a held byte (Settings.hold_bytes) dropped
    in_play: list = None  # item bytes this try saw change with no pickup freeze after (see explore)
    item_bytes: str = ""  # the item bytes its places are spelled with (Settings.item_bytes when it was sent)


def supplies(memory, settings):
    """What a state holds of each hoarded byte (see keep_more: spendable things like missiles and energy), divided by its
    scale."""
    indices, scales = _hoarded_columns(settings.keep_more)
    return tuple((memory.take(indices) / scales).tolist())


@functools.lru_cache(maxsize=4)
def _hoarded_columns(keep_more):
    """keep_more parsed once, for reading all its bytes at once: one by one, with the list parsed each time, supplies
    took 30 us at 111 bytes (now 2-7 us), on every worker step and for every live save at a relearn."""
    entries = [item.partition(":") for item in hoard.entries(keep_more)]
    return np.array([int(index) for index, _, _ in entries], np.int64), np.array([float(scale or 1) for _, _, scale in entries])


def hoarded(settings):
    """keep_more's entries as (index, ":", scale) triples."""
    return [item.partition(":") for item in hoard.entries(settings.keep_more)]


def beats(a, b):
    """
    Whether visit a = (supplies, path length) makes visit b unnecessary: a holds at least as much of
    everything, and either more of something or the same with a path no longer.
    """
    (held_a, length_a), (held_b, length_b) = a, b
    return all(x >= y for x, y in zip(held_a, held_b)) and (held_a != held_b or length_a <= length_b)


# Go-Explore's random exploration repeats the previous action most of the time, so it makes sustained moves (a full
# jump, a run across a room) instead of jittering in place. Each try lowers it by a random amount up to GAME.repeat_spread, so
# some tries jitter: tapping a button many times in a row (firing several shots) is near impossible with long holds.
# A share of tries runs GAME.long_try_factor times longer: pauses (an item jingle, a door) can outlast a normal try, and a
# try that ends inside one finds nothing new, so the lineage would stop there.
# Records: a save is kept whenever a byte that rarely changes in this room sets a new record low or high there (e.g. a
# boss's hit points dropping), as its own place: progress that rooms and positions can't see. "Rarely" is judged per
# room: a boss's health byte is a shared enemy slot that changes all over the map (FINDINGS "Fight-aware records").
_last_values = {}  # per worker process: (room, byte) -> its value the last time it changed there
_room_changes = {}  # per worker process: room -> (how often each byte changed there, steps watched)
_records = {}  # per worker process: (room, byte) -> (lowest, highest, went down, went up, records)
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


DOOR_PROBE_FRAMES = 2 * GAME.door_probe_steps * FRAMES_PER_STEP


class DoorWatch:
    """Door crossings: a camera move the game makes while it ignores input (probe_input: a door's scroll, an elevator)
    that adds up to more than half a screen. One unbroken camera move is probed once, after GAME.door_probe_after pixels.
    The room key a chain's hold used for "spent to open something" (a room new to the archive) was dead-reckoned screens:
    too fine in the red door's corridor, too coarse at Kraid's door, where the archive kept no save inside."""

    def __init__(self):
        self.steps, self.moved, self.probed, self.door, self.counted = [], [0, 0], False, False, False

    def see(self, step, delta, probe, still):
        """delta: the camera's move this step (pixels, x and y: camera_move); still: the scroll didn't change at all (a
        name-table flip is no move but no stop either, mid-scroll); probe(): (apart, moved) as probe_input. Whether it
        probed."""
        if still:
            self.moved, self.probed, self.door, self.counted = [0, 0], False, False, False
            return False
        if not any(delta):
            return False
        self.moved = [m + abs(d) for m, d in zip(self.moved, delta)]
        probed = False
        if not self.probed and max(self.moved) >= GAME.door_probe_after:
            apart, moved = probe()
            self.probed, self.door, probed = True, apart <= GAME.frozen_diff and moved, True
        if self.door and not self.counted and (self.moved[0] > SCREEN_SIZE[0] // 2 or self.moved[1] > SCREEN_SIZE[1] // 2):
            self.steps.append(step)
            self.counted = True
        return probed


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


def explore(emulator, rng, settings, known, start, start_state, start_path_length, start_place, start_position=None, start_style=None, anchors=None):
    """known: the archive's kept visits per place (shared_places.Known)."""
    global _seen
    died = False
    emulator.load(start_state)
    memory = emulator.memory(start_state)
    _seen = (memory.copy(), memory.copy()) if _seen is None else seeing(_seen, memory)
    # An acquisition (an item, a tank): a byte new beside anything seen (brings) while the game ignores input (its jingle) for
    # GAME.long_freeze steps or more, holding once the game listens again by itself (waiting: until then).
    acquired, waiting, frozen_at, frozen_since, probe_frames, rose = [], [], 0, 0, 0, []
    # An item byte changes only when something is picked up, and a pickup freezes the game within GAME.rise_steps: an
    # item byte that changes with no freeze after (a clock, a list that also records other events) is reported (in_play)
    # and leaves the list (hoard.item_bytes).
    item_indices = np.array([b for b, _, _ in _item_list(settings.item_bytes)], np.int64)
    unexplained, in_play = {}, set()  # item byte -> step it changed with no freeze seen since; the reported ones
    lost_at, respawned_at = None, None  # where the try was when it went lost; the step a known look re-placed it far away
    kraid_low, kraid_killed = None, False
    statue_at_start = bool(emulator.memory(start_state)[KRAID_STATUE_INDEX] & 3)  # a try that starts with Kraid dead killed nothing
    doors, drops = DoorWatch(), []  # door crossings; steps a held byte dropped (go_explore.kept_holding)
    hold_bytes = [int(b) for b in settings.hold_bytes.split(",") if b]
    changed = None
    found, progress, gaps = {}, Progress(), []
    previous_memory = None
    buttons = actions(True)
    # Inherited styles: each try presses buttons with its start save's odds, mutated a little; what it finds inherits
    # them. Lineages whose style pays (e.g. rarely spending what they carry) spread by selection.
    # Macros (Settings.macros): button sequences mined from earlier tries, offered as extra choices; a chosen one plays
    # out step by step (pressed keeps single buttons, so routes replay as before).
    macros = _macros(settings)
    choices = pickable(buttons) + len(macros)
    inherited = np.zeros(choices) if start_style is None else np.resize(style_values(start_style), choices)
    style = inherited + rng.normal(0, GAME.style_mutation, choices)
    odds = np.exp(style - style.max())
    odds /= odds.sum()
    queued = []

    def pick():
        choice = rng.choice(choices, p=odds)
        if choice >= pickable(buttons):
            queued.extend(macros[choice - pickable(buttons)])
            return queued.pop(0)
        return choice
    action = pick()
    stale = 0
    idle_steps = 0
    settling = still = 0
    lost = False  # since the game waited, until a known look places the try (see recognise)
    new_anchors = {}
    anchors = {} if anchors is None else anchors
    history = start_place[1] if start_place[0] == "screen" else ()
    # Graph places (Josh, Dec 4: what's around me, recursively, plus how far I've come): a screen place can carry how
    # far the camera moved since its picture cell began, so a stretch that looks the same throughout (a shaft of
    # identical pillars) still splits by height. The context (cells before) is the graph part.
    since_step = screen_scheme(settings)[4] if settings.place_scheme.startswith("screen:") else 0
    if since_step:
        since = tuple(v * since_step for v in start_place[2]) if start_place[0] == "screen" and len(start_place) > 2 else (0, 0)
        since_scroll = emulator.scroll(start_state)
    scrolling = settings.place_scheme.startswith("scroll:")
    if scrolling:
        previous_scroll = emulator.scroll(start_state)
        position = start_position if start_position is not None else travelled(start_place, previous_scroll, settings)
    pressed = bytearray()
    repeat_probability = GAME.repeat_probability - rng.random() * GAME.repeat_spread
    length = settings.steps_per_segment * (GAME.long_try_factor if rng.random() < GAME.long_try_share else 1)
    for step in range(length):
        if queued:
            action = queued.pop(0)
        elif rng.random() > repeat_probability:
            action = pick()
        press = len(buttons) - 1 if presses_start(idle_steps, waiting, step - frozen_since) else action  # START: see the idle check below
        if press != action and not lost:
            lost_at = position if scrolling else None
        lost = lost or press != action
        waiting = waiting if press == action else []
        idle_steps = 0 if press != action else idle_steps
        emulator.run(buttons[press], FRAMES_PER_STEP, picture=uses_picture(settings))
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
            progress.see_change(previous_memory, full_memory, changed)
            # A pickup's own steps are loud (83-131 bytes changed, two steps at the missiles'): the freeze shows after.
            fresh = changed if changed_before is not None else np.arange(len(full_memory))  # the first step's bytes all count
            now = full_memory[fresh]
            rose = rose[1 - GAME.rise_steps:] + [fresh[brings(now, (_seen[0][fresh], _seen[1][fresh]))]]
            candidates = np.unique(np.concatenate(rose))
            if len(candidates) and len(changed) <= GAME.quiet_changes:
                probe_frames += PROBE_FRAMES
                waiting, frozen_since, frozen_at, heard = watched_freeze(waiting, frozen_since, frozen_at, step, frozen(emulator, state),
                                                                         candidates, full_memory)
                acquired += heard
                rose = []
            elif waiting and step - frozen_at >= GAME.listen_every:
                probe_frames += PROBE_FRAMES
                if frozen(emulator, state):
                    frozen_at = step  # still watched (see watched_freeze)
                else:
                    acquired += [(b, v) for b, v in waiting if full_memory[b] == v and step - frozen_since >= GAME.long_freeze]
                    waiting = []
            if len(item_indices):
                unexplained |= {int(b): step for b in np.intersect1d(changed, item_indices) if int(b) not in in_play}
                if unexplained:
                    probe_frames += PROBE_FRAMES
                    if frozen(emulator, state):
                        unexplained = {}
                    in_play |= {b for b, at in unexplained.items() if step - at >= GAME.rise_steps}
                    unexplained = {b: at for b, at in unexplained.items() if b not in in_play}
            _seen[0][fresh] |= now
            _seen[1][fresh] = np.maximum(_seen[1][fresh], now)
            if any(full_memory[b] < previous_memory[b] for b in hold_bytes):
                drops.append(step)
        previous_memory = full_memory
        if (hp := kraid_hp(full_memory)) is not None:  # grading only
            kraid_low = hp if kraid_low is None else min(kraid_low, hp)
        kraid_killed = kraid_killed or (bool(full_memory[KRAID_STATUE_INDEX] & 3) and not statue_at_start)
        # Tries play on through a game over: dying can be a strategy (a continue refills energy and keeps items).
        died = died or GAME.game_over(memory)
        if scrolling:
            scroll = emulator.scroll(state)
            if hold_bytes and doors.see(step, camera_move(previous_scroll, scroll), lambda: probe_input(emulator, state, GAME.door_probe_steps),
                                        scroll == previous_scroll):
                probe_frames += DOOR_PROBE_FRAMES
            position = moved(position, previous_scroll, scroll, scroll_block(settings))
            still = still + 1 if scroll == previous_scroll else 0
            settled = False
            if room_load(previous_scroll, scroll):
                settling = GAME.settle_steps
            elif settling:
                settling -= 1
                settled = not settling
            if settled or (still == GAME.settle_steps and not settling):
                was_lost = lost
                position, lost = recognise(anchors, new_anchors, screen_look(emulator.nametable(state), scroll),
                                           position, scroll, settled, lost)
                # Re-placed more than a screen from where it went lost: a respawn (a game over resumes at the area's
                # entrance). A door or an item's jingle is re-placed at or next to the same spot.
                if was_lost and not lost and lost_at is not None and respawned_at is None and not within_a_screen(lost_at, position):
                    respawned_at = step
            unsure = settling or lost  # no save is kept between a jump and its settle, or while the try is lost
            previous_scroll = scroll
            values = player_values(memory, settings)
            extra = inventory_part(full_memory, settings)
            items = item_part(full_memory, settings)
            if settings.player_world:
                values, at = (), world_position(position, scroll, memory, settings)
            else:
                at = position
            place = scroll_place(at, settings) + player_part(values, settings) + extra + items
            room = ("room",) + tuple(p // SCREEN for p in at) + items
        elif uses_picture(settings):
            place, history = picture_place(history, emulator.gray(), settings)
            if since_step:
                scroll_now = emulator.scroll(state)
                # Counted from the last room load, not the last picture change: a shaft of repeating pillars cycles
                # through a few pictures, and resetting at each change lost the height (a shaft race went 0 for 8).
                since = (0, 0) if room_load(since_scroll, scroll_now) else moved(since, since_scroll, scroll_now, since_step)
                since_scroll = scroll_now
                place = place + (tuple(v // since_step for v in since),)
        else:
            place = learned_places.ram_place(full_memory, learned_model(settings))
        length = start_path_length + step + 1
        held = supplies(memory, settings)
        new = place not in known and place not in found
        rivals = known.get(place, []) + ([(found[place][2], found[place][1])] if place in found else [])
        if not (scrolling and unsure) and not any(beats(rival, (held, length)) for rival in rivals):
            found[place] = (state, length, held, tuple(position) if scrolling else None)
        if new:
            gaps.append(stale + 1)
            stale = 0
        else:
            stale += 1
        if changed is not None and not (scrolling and lost):  # a lost try's room is a guess: its records would land in the wrong room
            # Records need a room-sized grouping to pile up (GAME.progress_records per room): a scrolling place's screen, not
            # its 16 px cell (which split one room's records 600 ways and grew a change count per cell per worker).
            room = room if scrolling else room_of(place)
            counts, seen = _room_changes.get(room, (np.zeros(len(full_memory), np.int64), 0))
            counts[changed] += 1
            seen += 1
            _room_changes[room] = (counts, seen)
            # Only isolated changes: a hit lowers hit points in one jump; moving things change step after step.
            if changed_before is None:
                isolated = changed
            else:
                was = np.zeros(len(full_memory), bool)
                was[changed_before] = True
                isolated = changed[~was[changed]]
            rare = isolated[counts[isolated] < GAME.room_rare_rate * seen] if seen > GAME.room_warmup_steps else []
            for b in rare:
                b, value = int(b), int(full_memory[b])
                low, high, went_down, went_up, count = _records.get((room, b), (value, value, 0, 0, 0))
                # Dominant direction: went_down / went_up count this room's jumps each way, and progress is whichever
                # way it jumps more (a boss that heals still counts; one-way-only would drop him).
                last = _last_values.get((room, b), value)
                went_down, went_up = went_down + (value < last), went_up + (value > last)
                _last_values[(room, b)] = value
                down = went_down > went_up
                one_way = max(went_down, went_up) >= GAME.dominance * min(went_down, went_up) + 1  # a clear lead, not a coin flip
                count += value < low or value > high
                # A save matching the record is offered too, under the same place, so the keep rule (beats) swaps in
                # one that got there holding more: the cheapest way to each level of progress.
                at_record = value <= low if down else value >= high
                if at_record and one_way and count >= GAME.progress_records and not (scrolling and unsure):
                    value_place = ("record", room, b, value)
                    rivals = known.get(value_place, []) + ([(found[value_place][2], found[value_place][1])] if value_place in found else [])
                    if not any(beats(rival, (held, length)) for rival in rivals):
                        found[value_place] = (state, length, held, tuple(position) if scrolling else None)
                _records[(room, b)] = (min(low, value), max(high, value), went_down, went_up, count)
        if step % PROGRESS_SAMPLE_EVERY == 0:
            progress.see(emulator.memory(state), emulator.nametable(state))
    if waiting:  # the try ended frozen
        idled, frames = listens_again(emulator, state)
        probe_frames += frames
        long = idled is not None and step + idled - frozen_since >= GAME.long_freeze
        acquired += [(b, v) for b, v in waiting if long and emulator.memory()[b] == v]
    end_room = (room if scrolling else room_of(place)) if changed is not None else None
    if changed is not None and len(changed) <= GAME.quiet_changes and end_room not in _waits_end:  # a quiet last step: maybe ignoring input for good
        won, frames = beaten(emulator, state)
        probe_frames += frames
        if not won and frames > PROBE_FRAMES and not died:  # a death's freeze isn't the room's: the escape shaft kills often
            _waits_end.add(end_room)
        if won:
            found[BEATEN] = (state, start_path_length + step + 1, supplies(emulator.view(state), settings), tuple(position) if scrolling else None)
    segment = Segment(start, found, progress, (step + 1) * FRAMES_PER_STEP + probe_frames, gaps, bytes(pressed), zlib.crc32(start_state),
                      died, np.asarray(style, np.float16).tobytes())
    segment.anchors = new_anchors
    segment.acquired = acquired
    segment.respawned_at = respawned_at
    segment.door_steps, segment.drop_steps = doors.steps, drops
    segment.kraid_low, segment.kraid_killed = kraid_low, kraid_killed
    segment.in_play = sorted(in_play)
    segment.item_bytes = settings.item_bytes
    return segment


_worker_macros = None


def _macros(settings):
    """The mined macros (lists of action indices, one per step) named by Settings.macros, loaded once per worker."""
    global _worker_macros
    if _worker_macros is None:
        _worker_macros = json.loads(Path(settings.macros).read_text()) if settings.macros else []
    return _worker_macros


SPRITE_PAGE = np.arange(0x200, 0x300)  # the OAM copy most NES games DMA from page 2: y, tile, attributes, x per sprite


def sprite_look(memory):
    """What's on screen, as the set of visible sprite tiles: a boss's tiles appear nowhere else."""
    oam = memory.take(SPRITE_PAGE).reshape(64, 4)
    return hash(frozenset(oam[oam[:, 0] < 0xEF, 1].tolist()))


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
        start, start_state, start_path_length, start_place, start_position, start_style, snapshot, updates, keep_more, item_bytes, anchor_updates = task
        settings = dataclasses.replace(settings, keep_more=keep_more, item_bytes=item_bytes)  # item bytes: a short text per task, as new places carry their own item sets
        if snapshot:  # the archive's log so far (shared_places), and from now on only what follows it
            known = shared_places.Known(snapshot)
        for place, visit in updates:
            known.add(place, visit)
        for look, origin in anchor_updates:
            anchors[look] = origin  # the main process's choice wins over this worker's own first sighting
        segment = explore(emulator, rng, settings, known, start, start_state, start_path_length, start_place, start_position, start_style, anchors)
        segment.keep_more = settings.keep_more
        segment.found = {place: (state, length, held, position, sprite_look(emulator.view(state)))
                         for place, (state, length, held, position) in segment.found.items()}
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
        self.keep_more = settings.keep_more
        shared_places.remove_orphans(SNAPSHOTS)
        atexit.register(self._remove_snapshots)  # /dev/shm is memory: an explorer stopped mid-chunk mustn't leave them
        self._snapshots, self._stale, self._unshared = {}, True, [False] * count  # snapshot number -> path
        # Per worker: the snapshot it holds, and the one it will hold after each task it was sent. A snapshot goes once
        # every worker holds a newer one: a worker still starting up may not have opened the one before.
        self._holding, self._after_task = [0] * count, [deque() for _ in range(count)]
        self.item_bytes = settings.item_bytes

    def relearned(self, keep_more):
        """Workers hoard keep_more from their next task on, with a snapshot of the main process's rebuilt log."""
        self.keep_more = keep_more
        self._stale = True

    def _share(self, updates):
        """The log so far as the workers' shared snapshot: each takes it with its next task, then only what follows."""
        number = max(self._snapshots, default=0) + 1
        self._snapshots[number] = shared_places.write(updates, f"{SNAPSHOTS}-{os.getpid()}-{id(self)}-{number}")
        self._updates_sent = [len(updates)] * self.count
        self._unshared, self._stale = [True] * self.count, False

    def send(self, worker_index, start, start_state, start_path_length, start_place, start_position, start_style, updates, anchor_log=()):
        """
        updates is the main process's full, append-only log of (place, (supplies, path length)) updates: shared with the
        workers as a snapshot (shared_places), and what follows it UPDATES_PER_TASK at a time.
        """
        if self._stale:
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
                                              self.keep_more, self.item_bytes, anchors))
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
