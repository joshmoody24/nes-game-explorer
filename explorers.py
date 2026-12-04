"""
Worker processes that press random buttons from saved states, one emulator each.

Each worker keeps its own copy of the known places and the path length of the state kept for each, so
it can send back only states that are new or reached by a shorter path. The main process keeps an append-only log of (place, path length) updates,
so keeping a worker in sync just means sending the updates logged since its last task.
"""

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
from emulator import Emulator
import learned_places

from metroid import ENERGY_TANKS, GAME_MODE, GAME_OVER, ITEMS, MAP_X, MAP_Y, MAX_MISSILES, ROOM_X, ROOM_Y, area_of, at
from progress import Progress

ROM = "roms/metroid.nes"
PROGRESS_SAMPLE_EVERY = 25


@dataclass(frozen=True)
class Settings:
    steps_per_segment: int = 50
    macros: str = ""  # a JSON file of mined macros (see mine_macros.py); empty is off
    # Hoarding: comma-separated memory indices (memory() numbering, optionally "index:scale") of things random
    # play spends. Each place keeps every visit that no other visit beats on all of them (see beats), so
    # nothing is traded for anything else; a state holding more can become one holding less, not back. Empty
    # keeps just the shortest path.
    keep_more: str = ""
    block_size: int = 32  # pixels per side of the position blocks that split a room into places
    # What a place is: "hand" (Metroid's map and inventory bytes, see hand_made_place), or a game-agnostic scheme:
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
    # Every grid size at once: >1 files each save under this many scroll places, the block (and player step) doubling
    # each level (("room", screen x, screen y, L, ...): see explore). A save is new if new at any level; go_explore shares attention evenly across levels.
    place_levels: int = 1
    # One measurement per axis: place position = the player's world position (dead-reckoned camera + the player's offset
    # on screen), with no separate player part, so the camera and a player byte never count the same move twice.
    player_world: bool = True
    # Diagnostic, Metroid-specific: grid places on the game's own coordinates (map cell * screen + position in it)
    # instead of tracked ones, to tell bad coordinates from bad grain or save choice (audit, Dec 3).
    true_world: str = ""  # the axes ("x", "y" or "xy") taken from the game; the others are tracked
    anchor_rooms: bool = False  # experiment: after a room load the camera is placed by what the load shows (anchored)
    # Learned inventory (checks/learn_inventory.py, once per game from earlier runs' saves): these bytes' values join
    # every place, as hand places' items fields do. Comma-separated memory() indices; empty is off.
    inventory_bytes: str = ""


def location(memory, settings):
    """Which room and roughly where in it."""
    return (area_of(memory), int(memory[MAP_Y]), int(memory[MAP_X]),
            int(memory[ROOM_X]) // settings.block_size, int(memory[ROOM_Y]) // settings.block_size)


def hand_made_place(memory, settings):
    """Where (see location) and progress counters."""
    return (*location(memory, settings),
            int(memory[at(ITEMS)]), int(memory[at(ENERGY_TANKS)]), int(memory[at(MAX_MISSILES)]) // 5)


def screen_cell(gray, width, height, levels):
    """gray (brightness 0-1, see Emulator.gray) averaged over a width x height grid, each cell cut to levels steps."""
    rows, columns = gray.shape[0] // height, gray.shape[1] // width
    small = gray[:rows * height, :columns * width].reshape(height, rows, width, columns).mean(axis=(1, 3))
    return np.minimum(small * levels, levels - 1).astype(np.uint8).tobytes()


def screen_scheme(settings):
    """(width, height, levels, cells of context) of a screen place scheme."""
    width, height, levels, *context = (int(v) for v in settings.place_scheme.removeprefix("screen:").split(","))
    return width, height, levels, (context or [0])[0]


def screen_place(history, gray, settings):
    """A screen place, and the history of different cells it extends (see Settings.place_scheme)."""
    width, height, levels, context = screen_scheme(settings)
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


SCREEN = 256  # px: a room of a scrolling place (see the levels in explore)
SCROLL_RANGE = (512, 480)  # the picture chip scrolls over two name tables each way: 2 x 256 wide, 2 x 240 tall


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
        on_screen = [(v - s) % r if on else v for v, s, r, on in zip(on_screen, scroll, (256, 240), scrolled)]
    return tuple(c + o for c, o in zip(camera, on_screen + [0] * (2 - len(on_screen))))


def player_part(values, settings):
    step = player_step(settings)
    return tuple(v // step for v in values) if step else ()


def travelled(start_place, scroll, settings):
    """Where dead reckoning starts a try: the exact position its start place stands for (see Settings.place_scheme)."""
    block = scroll_block(settings)
    if start_place[0] == "room":  # ("room", screen x, screen y, level, cell x, cell y, ...)
        block, cell = block << start_place[3], start_place[4:]
    elif start_place[0] == "scroll":
        cell = start_place[1:]
    else:
        return scroll
    return tuple(b * block + s % block for b, s in zip(cell, scroll))


CUT = 16  # pixels: a camera move bigger than this in one step is a jump (a new room loading), not travel


def moved(position, previous_scroll, scroll, block):
    """position plus the camera's move between two scroll readings, each axis taken the short way round. A jump
    (see CUT) isn't travel: it moves position only by the jump's remainder modulo block, which keeps position and scroll
    in step modulo block (travelled relies on that) and keeps position continuous across a room change."""
    def step(p, q, s, r):
        move = (s - q + r // 2) % r - r // 2
        return p + (move if abs(move) <= CUT else (move + block // 2) % block - block // 2)
    return tuple(step(p, q, s, r) for p, q, s, r in zip(position, previous_scroll, scroll, SCROLL_RANGE))


def room_load(previous_scroll, scroll):
    """Whether the camera jumped (a room load) rather than moved; a flip of exactly one name table is no jump."""
    return any(CUT < abs(m) != r // 2 for m, r in (((s - q + r // 2) % r - r // 2, r) for q, s, r in zip(previous_scroll, scroll, SCROLL_RANGE)))


ANCHOR_SPACING = 1 << 16  # px between rooms' anchored origins: far more than any room is wide


def anchored(scroll, nametable):
    """Where the camera is put after a room load (Settings.anchor_rooms): an origin that depends only on what the load
    shows (the scroll it lands on and the background it draws), plus that scroll. Entering a room by the same door
    always gives the same coordinates, whatever route led there; tracked coordinates kept every load's lost remainder,
    so one spot had as many coordinates as routes had loads (FINDINGS 2026-12-03, the 2x2)."""
    key = zlib.crc32(bytes(nametable) + bytes(f"{scroll}", "ascii"))
    return tuple(ANCHOR_SPACING * (key >> (16 * axis) & 0xFFFF) + s for axis, s in enumerate(scroll))


def scroll_place(position, settings):
    block = scroll_block(settings)
    return ("scroll",) + tuple(p // block for p in position)


def place_of_state(emulator, state, settings):
    """The place of a stored state with no history; a screen scheme draws one more frame from it to see the picture."""
    if settings.place_scheme.startswith("scroll:"):
        return scroll_place(emulator.scroll(state), settings) + player_part(player_values(emulator.view(state), settings), settings)
    if learned_model(settings) and not uses_picture(settings):
        return learned_places.ram_place(emulator.memory(state), learned_model(settings))
    if not uses_picture(settings):
        return hand_made_place(emulator.view(state), settings)
    emulator.load(state)
    emulator.run(0, 1, picture=True)
    return picture_place((), emulator.gray(), settings)[0]


def room_of(place):
    """The coarse part of a place: what record places and layer rules count as one room."""
    if place[0] == "record":
        return place[1]
    if place[0] == "room":
        return place[:3]
    return place if place[0] in ("screen", "scroll") else tuple(place[:3])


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


def supplies(memory, settings):
    """What a state holds of each hoarded byte (see keep_more: spendable things like missiles and energy), divided by its
    scale. Not to be confused with a hand-made place's kit (items, tanks, missile capacity: see places.kit)."""
    return tuple(int(memory[int(index)]) / float(scale or 1)
                 for index, _, scale in (item.partition(":") for item in settings.keep_more.split(",") if item and item != "none"))


def beats(a, b):
    """
    Whether visit a = (supplies, path length) makes visit b unnecessary: a holds at least as much of
    everything, and either more of something or the same with a path no longer.
    """
    (held_a, length_a), (held_b, length_b) = a, b
    return all(x >= y for x, y in zip(held_a, held_b)) and (held_a != held_b or length_a <= length_b)


# Go-Explore's random exploration repeats the previous action most of the time, so it makes sustained moves (a full
# jump, a run across a room) instead of jittering in place. Each try lowers it by a random amount up to REPEAT_SPREAD, so
# some tries jitter: tapping a button many times in a row (firing several shots) is near impossible with long holds.
REPEAT_PROBABILITY, REPEAT_SPREAD = 0.99, 0.09  # FINDINGS "Long holds"
STYLE_MUTATION = 0.3  # log-scale noise on each try's inherited button odds (FINDINGS "Evolving button styles")
# A share of tries runs LONG_TRY_FACTOR times longer: pauses (an item jingle, a door) can outlast a normal try, and a
# try that ends inside one finds nothing new, so the lineage would stop there.
LONG_TRY_SHARE, LONG_TRY_FACTOR = 0.1, 4
IDLE_STEPS = 30  # steps of the same bytes changing before START is pressed (a game over idled at once)
# Records: a save is kept whenever a byte that rarely changes in this room sets a new record low or high there (e.g. a
# boss's hit points dropping), as its own place: progress that rooms and positions can't see. "Rarely" is judged per
# room: a boss's health byte is a shared enemy slot that changes all over the map (FINDINGS "Fight-aware records").
ROOM_RARE_RATE = 0.05  # a byte changing on fewer of a room's steps than this counts as rarely changing there
ROOM_WARMUP_STEPS = 500  # steps watched in a room before its change rates are trusted
DOMINANCE = 2  # progress's direction must lead the other at least this many times over
PROGRESS_RECORDS = 3  # one-way records a byte must set in a room before its records count (junk bytes stop sooner)
_last_values = {}  # per worker process: (room, byte) -> its value the last time it changed there
_room_changes = {}  # per worker process: room -> (how often each byte changed there, steps watched)
_records = {}  # per worker process: (room, byte) -> (lowest, highest, went down, went up, records)


@functools.cache
def grids(settings):
    """The (scroll block, player step) of each grid level a save is filed under (see place_levels)."""
    return tuple((scroll_block(settings) << level, player_step(settings) << level)
                 for level in range(settings.place_levels))


def style_values(style):
    """A style as floats. Stored as float16 bytes: a tuple of ~70 Python floats per save was 1.4 GB of a 1M-save archive
    (every try mutates its style, so none are shared); older checkpoints hold tuples."""
    return np.frombuffer(style, np.float16).astype(float) if isinstance(style, bytes) else np.asarray(style, float)


def explore(emulator, rng, settings, known, start, start_state, start_path_length, start_place, start_position=None, start_style=None):
    """known: the archive's kept visits per place (KnownPlaces)."""
    died = False
    emulator.load(start_state)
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
    style = inherited + rng.normal(0, STYLE_MUTATION, choices)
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
    history = start_place[1] if start_place[0] == "screen" else ()
    scrolling = settings.place_scheme.startswith("scroll:")
    if scrolling:
        previous_scroll = emulator.scroll(start_state)
        position = start_position if start_position is not None else travelled(start_place, previous_scroll, settings)
    pressed = bytearray()
    repeat_probability = REPEAT_PROBABILITY - rng.random() * REPEAT_SPREAD
    length = settings.steps_per_segment * (LONG_TRY_FACTOR if rng.random() < LONG_TRY_SHARE else 1)
    for step in range(length):
        if queued:
            action = queued.pop(0)
        elif rng.random() > repeat_probability:
            action = pick()
        press = len(buttons) - 1 if idle_steps >= IDLE_STEPS else action  # START: see the idle check below
        idle_steps = 0 if press != action else idle_steps
        emulator.run(buttons[press], FRAMES_PER_STEP, picture=uses_picture(settings))
        pressed.append(press)
        state = emulator.save()
        memory = emulator.view(state)
        full_memory = emulator.memory(state)
        if previous_memory is not None:
            changed_before, changed = changed, full_memory != previous_memory
            # The game is waiting (a game-over or title screen) when exactly the same bytes (its timers) change step
            # after step; in play the set keeps shifting. START is what such screens wait for, and in Metroid a game
            # over's continue was the only way out of Ridley's lair for the lineages that beat him.
            idle_steps = idle_steps + 1 if changed_before is not None and np.array_equal(changed, changed_before) else 0
            progress.see_change(previous_memory, full_memory)
        previous_memory = full_memory
        # Tries play on through a game over: dying can be a strategy (a continue refills energy and keeps items).
        died = died or memory[GAME_MODE] == GAME_OVER
        if scrolling:
            scroll = emulator.scroll(state)
            if settings.anchor_rooms and room_load(previous_scroll, scroll):
                position = anchored(scroll, emulator.nametable(state))
            else:
                position = moved(position, previous_scroll, scroll, scroll_block(settings))
            previous_scroll = scroll
            values = player_values(memory, settings)
            extra = tuple(int(memory[int(b)]) for b in settings.inventory_bytes.split(",") if b)
            if settings.true_world:  # diagnostic (Metroid's own map cell and position), see Settings.true_world
                true = (int(memory[MAP_X]) * 256 + int(memory[ROOM_X]), int(memory[MAP_Y]) * 240 + int(memory[ROOM_Y]))
                tracked = world_position(position, scroll, memory, settings) if settings.player_bytes else true
                values, at = (), tuple(t if axis in settings.true_world else k for axis, t, k in zip("xy", true, tracked))
            elif settings.player_world:
                values, at = (), world_position(position, scroll, memory, settings)
            else:
                at = position
            place = scroll_place(at, settings) + player_part(values, settings) + extra
            # Each place starts with its room, the screen it's on (SCREEN px of the world): what records, focus and
            # room order count as one room, as a hand-made place's map cell is.
            room = ("room",) + tuple(p // SCREEN for p in at)
            levels = [room + (level,) + tuple(p // block for p in at) + tuple(v // step for v in values) + extra
                      for level, (block, step) in enumerate(grids(settings))] if len(grids(settings)) > 1 else [place]
        elif uses_picture(settings):
            place, history = picture_place(history, emulator.gray(), settings)
        elif learned_model(settings):
            place = learned_places.ram_place(full_memory, learned_model(settings))
        else:
            place = hand_made_place(memory, settings)
        length = start_path_length + step + 1
        held = supplies(memory, settings)
        new = False
        for offered in levels if scrolling else [place]:
            new = new or (offered not in known and offered not in found)
            rivals = known.get(offered, []) + ([(found[offered][2], found[offered][1])] if offered in found else [])
            if not any(beats(rival, (held, length)) for rival in rivals):
                found[offered] = (state, length, held, tuple(position) if scrolling else None)
        if new:
            gaps.append(stale + 1)
            stale = 0
        else:
            stale += 1
        if changed is not None:
            # Records need a room-sized grouping to pile up (PROGRESS_RECORDS per room): a scrolling place's screen, not
            # its 16 px cell (which split one room's records 600 ways and grew a change count per cell per worker).
            room = room if scrolling else room_of(place)
            counts, seen = _room_changes.get(room, (np.zeros(len(changed), np.int64), 0))
            counts, seen = counts + changed, seen + 1
            _room_changes[room] = (counts, seen)
            # Only isolated changes: a hit lowers hit points in one jump; moving things change step after step.
            isolated = changed if changed_before is None else changed & ~changed_before
            rare = np.flatnonzero(isolated & (counts < ROOM_RARE_RATE * seen)) if seen > ROOM_WARMUP_STEPS else []
            for b in rare:
                b, value = int(b), int(full_memory[b])
                low, high, went_down, went_up, count = _records.get((room, b), (value, value, 0, 0, 0))
                # Dominant direction: went_down / went_up count this room's jumps each way, and progress is whichever
                # way it jumps more (a boss that heals still counts; one-way-only would drop him).
                last = _last_values.get((room, b), value)
                went_down, went_up = went_down + (value < last), went_up + (value > last)
                _last_values[(room, b)] = value
                down = went_down > went_up
                one_way = max(went_down, went_up) >= DOMINANCE * min(went_down, went_up) + 1  # a clear lead, not a coin flip
                count += value < low or value > high
                # A save matching the record is offered too, under the same place, so the keep rule (beats) swaps in
                # one that got there holding more: the cheapest way to each level of progress.
                at_record = value <= low if down else value >= high
                if at_record and one_way and count >= PROGRESS_RECORDS:
                    value_place = ("record", room, b, value)
                    rivals = known.get(value_place, []) + ([(found[value_place][2], found[value_place][1])] if value_place in found else [])
                    if not any(beats(rival, (held, length)) for rival in rivals):
                        found[value_place] = (state, length, held, tuple(position) if scrolling else None)
                _records[(room, b)] = (min(low, value), max(high, value), went_down, went_up, count)
        if step % PROGRESS_SAMPLE_EVERY == 0:
            progress.see(emulator.memory(state), emulator.nametable(state))
    return Segment(start, found, progress, (step + 1) * FRAMES_PER_STEP, gaps, bytes(pressed), zlib.crc32(start_state),
                   died, np.asarray(style, np.float16).tobytes())


_worker_macros = None


def _macros(settings):
    """The mined macros (lists of action indices, one per step) named by Settings.macros, loaded once per worker."""
    global _worker_macros
    if _worker_macros is None:
        _worker_macros = json.loads(Path(settings.macros).read_text()) if settings.macros else []
    return _worker_macros


class KnownPlaces:
    """
    The archive's kept visits per place, as a worker needs them. Places are keyed by hash (every worker holds a copy, and
    a 1.4M-place archive's tuples took ~0.8 GB each), and a visit a later one beats is dropped, as the archive drops it.
    """

    def __init__(self):
        self._visits = {}

    def add(self, place, visit):
        key = hash(place)
        self._visits[key] = [kept for kept in self._visits.get(key, []) if not beats(visit, kept)] + [visit]

    def __contains__(self, place):
        return hash(place) in self._visits

    def get(self, place, default):
        return self._visits.get(hash(place), default)


SPRITE_PAGE = np.arange(0x200, 0x300)  # the OAM copy most NES games DMA from page 2: y, tile, attributes, x per sprite


def sprite_look(memory):
    """What's on screen, as the set of visible sprite tiles: a boss's tiles appear nowhere else."""
    oam = memory.take(SPRITE_PAGE).reshape(64, 4)
    return hash(frozenset(oam[oam[:, 0] < 0xEF, 1].tolist()))


def worker(connection, settings, seed, index):
    """
    Explores from the saves the main process sends. States travel compressed both ways, and each find arrives already
    described (its look): compressing and reading them in the main process took a third of its time on a big
    archive while the workers waited.
    """
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    rng = np.random.default_rng([seed, index])  # by worker index, not pid, so a run can be reproduced exactly
    known = KnownPlaces()
    # A reader thread takes tasks off the pipe as they arrive: with go_explore's PREFETCH the main process sends the next task
    # while this worker sends back a result, and two big messages crossing on a pipe deadlocked them.
    tasks = queue.SimpleQueue()

    def read_tasks():
        while (task := connection.recv()) is not None:
            tasks.put(task)
        tasks.put(None)
    threading.Thread(target=read_tasks, daemon=True).start()
    # EXPLORER_PROFILE=<file>: worker 0 profiles itself, saving every 100 tasks (workers are killed, never exit cleanly).
    profile = cProfile.Profile() if os.environ.get("EXPLORER_PROFILE") and index == 0 else None
    done = 0
    while (task := tasks.get()) is not None:
        if profile:
            profile.enable()
            done += 1
        start, start_state, start_path_length, start_place, start_position, start_style, updates = task
        for place, visit in updates:
            known.add(place, visit)
        segment = explore(emulator, rng, settings, known, start, zlib.decompress(start_state), start_path_length, start_place, start_position, start_style)
        segment.found = {place: (zlib.compress(state, 1), length, held, position, sprite_look(emulator.view(state)))
                         for place, (state, length, held, position) in segment.found.items()}
        if profile:
            profile.disable()
            if done % 100 == 0:
                profile.dump_stats(os.environ["EXPLORER_PROFILE"])
        connection.send(segment)


UPDATES_PER_TASK = 50_000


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
        self.count = count

    def send(self, worker_index, start, start_state, start_path_length, start_place, start_position, start_style, updates):
        """
        updates is the main process's full, append-only log of (place, (supplies, path length)) updates. A worker catches up
        UPDATES_PER_TASK at a time: the whole 1.4M-entry log in one message left every worker ~0.85 GB at its peak. Until it
        has caught up it only sends back some finds the archive already holds, which the archive then turns away.
        """
        sent = self._updates_sent[worker_index]
        batch = updates[sent:sent + UPDATES_PER_TASK]
        self._connections[worker_index].send((start, start_state, start_path_length, start_place, start_position, start_style, batch))
        self._updates_sent[worker_index] = sent + len(batch)

    def finished(self):
        """Blocks until at least one worker is done. Returns [(worker index, Segment)]."""
        ready = wait(self._connections)
        return [(self._connections.index(connection), connection.recv()) for connection in ready]

    def close(self):
        """Ends the workers at once: their unfinished tries are thrown away, and waiting for each to finish cost
        about a minute per run."""
        for process in self._processes:
            process.terminate()
        for process in self._processes:
            process.join()
