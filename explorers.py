"""
Worker processes that press random buttons from saved states, one emulator each.

Each worker keeps its own copy of the known places and the path length of the state kept for each, so
it can end a segment that has stopped finding anything new and send back only states that are new or
reached by a shorter path. The main process keeps an append-only log of (place, path length) updates,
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

from controls import FRAMES_PER_STEP, TURBO_FROM_ENVIRONMENT, actions, pickable
from emulator import Emulator
from metroid import ENERGY_TANKS, GAME_MODE, GAME_OVER, ITEMS, MAP_X, MAP_Y, MAX_MISSILES, ROOM_X, ROOM_Y, area_of, at
from place_extras import Extras
from progress import Progress

ROM = "roms/metroid.nes"
PROGRESS_SAMPLE_EVERY = 25


CUT = 16  # pixels: a camera move bigger than this in one step is a jump (a new room loading), not travel


@dataclass(frozen=True)
class Settings:
    steps_per_segment: int = 100
    room_rarity: bool = False  # with novel_values: judge "rarely changing" per room, not over the whole game
    room_rarity_rate: float = 0.0  # with room_rarity: the change rate below which a byte counts (0: RARE_CHANGE_RATE)
    macros: str = ""  # a JSON file of mined macros (see mine_macros.py); empty is off
    style_mutation: float = 0.0  # see explore: inherited button odds, mutated by this (log scale) each try; 0 is off
    long_try_share: float = 0.0  # see explore: this share of tries is long_try_factor times longer
    long_try_factor: int = 4
    turbo: bool = TURBO_FROM_ENVIRONMENT  # also offer A/B pressed every step instead of held (see controls.actions)
    # End a segment after this many steps in a row without a new place. None never ends early.
    stale_steps: int | None = None
    # Go-Explore's random exploration repeats the previous action most of the time, so it makes
    # sustained moves (a full jump, a run across a room) instead of jittering in place.
    repeat_probability: float = 0.9
    # Each segment lowers its repeat probability by a random amount up to this, so some segments jitter: tapping
    # a button many times in a row (firing several shots) is near impossible when presses are long holds.
    repeat_spread: float = 0.0
    # Hoarding: comma-separated memory indices (memory() numbering, optionally "index:scale") of things random
    # play spends. Each place keeps every visit that no other visit beats on all of them (see beats), so
    # nothing is traded for anything else; a state holding more can become one holding less, not back. Empty
    # keeps just the shortest path.
    keep_more: str = ""
    block_size: int = 32  # pixels per side of the position blocks that split a room into places
    # Diagnostic focus: map cells "y,x;y,x;..." a try must stay in (leaving ends it like a death). Empty: off.
    stay: str = ""
    # A try ends at game over (on) or plays on through the continue (off): dying can be a strategy (a continue refills
    # energy and keeps items), and a save whose tries only ever die is better faded for finding nothing (--productivity).
    stop_at_game_over: bool = True
    start_when_idle: bool = False  # press START once the game idles (same bytes changing for IDLE_STEPS steps)
    # Add a fingerprint of the background tile layout to places, so scenery damage (e.g. a barrier being shot
    # down) counts as progress. Pair with stay: scrolling also changes it.
    place_nametable: bool = False
    # Keep a save whenever a rarely-changing byte sets a new record low or high in this room (e.g. a boss's hit
    # points dropping, a hit counter rising), as its own place: progress that rooms and positions can't see. A byte
    # that has set records both ways in a room is not a progress counter; one counts only from its PROGRESS_RECORDS-th
    # one-way record on.
    novel_values: bool = False
    # What a place is: "hand" (Metroid's map and inventory bytes, see hand_made_place), or a game-agnostic scheme:
    # "screen:W,H,D[,N]", the picture shrunk to W x H cells of D gray levels (Go-Explore's domain-agnostic cell),
    # together with the N different cells seen before it: look-alike screens are told apart by where play came from.
    # "scroll:B": dead reckoning. The camera's moves (hardware scroll, see Emulator.scroll) added up since the start,
    # in B-pixel blocks; B must divide 32 so a place plus the current scroll pins down the exact position again.
    # "scroll:B,P" adds where the player is on screen: the controller-driven bytes (player_bytes) in steps of P.
    place_scheme: str = "hand"
    # memory() indices of the player's position, comma-separated; go_explore fills it in (see contingency.py).
    player_bytes: str = ""
    player_per_axis: int = 2  # how many controller-driven bytes per direction contingency picks (copies add places)
    # Height from the player's sprite instead of the up-down byte: the visible hardware sprite nearest the player's x
    # byte gives y. The jump test that finds the up-down byte is weak (a jump comes back down); left-right is strong.
    player_y_sprite: bool = False
    player_y_screen: bool = False  # diagnostic: the height byte is a screen y even when the x byte counts on the background
    player_x_scrolled: bool = False  # the x byte counts on the background, so screen x = x byte - scroll x (go_explore checks)
    # Experimental add-ons to scroll places, comma-separated (see place_extras.py), and what they learned at run start.
    place_extras: str = ""
    byte_picker: str = "sticky"
    extra_bytes: str = ""
    common_tiles: str = ""
    reference_state: str = ""  # file of the run's start save (the fuzzy add-on hashes RAM relative to it)
    # Every grid size at once: >1 files each save under this many scroll places, the block (and player step) doubling
    # each level (("room", screen x, screen y, L, ...): see explore). A save is new if new at any level; go_explore shares attention evenly across levels.
    place_levels: int = 1
    level_player: bool = True  # with place_levels: the player step doubles per level too (False keeps it fixed)
    # Every grid shape at once: "B1xP1,B2xP2,..." files each save under every listed grid (scroll block B px, player
    # step P px), attention shared evenly across grids like place_levels. Overrides place_levels when set.
    place_grids: str = ""
    # Dead reckoning from pixels instead of the NES scroll registers: each step, slide this frame's row and column
    # brightness profiles against the last frame's to see how the background moved (98% exact vs the hardware in
    # checks/pixel_scroll_check.py). A step whose best match is poor counts as a cut (no travel).
    pixel_scroll: bool = False
    # Record places (novel_values) group by the screen-sized dead-reckoning block instead of the place itself.
    screen_rooms: bool = False
    # One measurement per axis: place position = the player's world position (dead-reckoned camera + the player's offset
    # on screen), with no separate player part, so the camera and a player byte never count the same move twice.
    player_world: bool = False
    # Compass champions: each room (screen-sized block of the player's world position) has 8 places, one per compass
    # direction; a save's holding there is how far it got that way, so the keep rule keeps the one that went furthest.
    compass: bool = False
    # Drunkard's ruler: each room's cell size per axis is how far tries started there typically travel along it (median
    # of the last RULER_TRIES, rounded to a power of two in 8..256 px), on the player's world position.
    ruler: bool = False
    # Milestones: how many inventory-like bytes now differ from the run's start state is part of the place, so new
    # inventory (an item picked up, a capacity raised) makes places new again, as hand places' items fields do.
    # Inventory-like = novel_values' rare bytes never seen back at their start value and with few distinct values.
    milestones: bool = False
    # The player's look is part of the place: the sprite tiles drawn within 12 px of the player's screen position, in
    # groups of 16, so a new form (curled into a ball, a new suit) makes places new and its saves are kept.
    player_look: bool = False
    # Item bits: bits set since warm-up that this worker has never seen cleared, in bytes that matter when poked; their
    # count is part of the place. Inventory bits only ever get set; timers and toggles clear sooner or later.
    item_bits: bool = False
    item_bits_coarse: bool = False  # attach the item-bit count only to the coarsest grid level, not to every level
    # Which item bits are set, not how many: a junk bit and a real item then make different keys (a count lets a save
    # holding the item land on places held by saves whose junk bit gave the same count).
    item_bits_identity: bool = False
    # Learned inventory (ability test): the first time a rarely changing byte changes, try random play from the current
    # save with the byte as it is and reset to its warm-up value; if the reset clearly shrinks where play reaches, the
    # byte is an ability or an item, and its value joins every place (like hand places' items fields). Learns from the
    # examples a run meets; assumes nothing about items being permanent. Probe frames count toward the budget.
    abilities: bool = False
    # Learned inventory (checks/learn_inventory.py, once per game from earlier runs' saves): these bytes' values join
    # every place, as hand places' items fields do. Comma-separated memory() indices; empty is off.
    inventory_bytes: str = ""
    # With grid levels: the coarsest level's places also hold each hoarded amount (keep_more) rounded to a power of
    # two, so a save carrying more into an area explored empty-handed is new there, and its lineage gets attention.
    coarse_holdings: int = 0  # how many of the coarsest levels hold it (0: off)
    carried_bytes: str = ""  # with coarse_holdings: these memory() indices instead of keep_more's
    ability_evidence: bool = False  # with abilities: accumulate tests across places instead of one test per byte
    # Milestones in the keep rule instead of the place: a save holding more inventory-like changes beats one holding fewer
    # in the same place (like more missiles), so a save with a new item replaces old ones instead of being dropped.
    milestone_holdings: bool = False
    # Nearest-center places (k-center): >0 makes a place the nearest known center within this many pixels (L-infinity
    # over scroll position and player bytes), else the save starts a new center. No grid, so no cell edges.
    place_radius: int = 0
    # Split a place when it earns it (crowding version): >0 starts each place as a coarse scroll block (8x the scheme's
    # block) and splits it into finer ones once play has landed in it on this many steps, down to the scheme's block.
    place_split: int = 0
    scroll_cut: int = CUT  # experiment: a camera move above this many px in one step counts as a jump, not travel
    settled_saves: bool = False  # see explore: offer only steps where the player's height didn't change
    # Stitched world map: after each camera jump, look the background layout up in a map of layouts seen so far and put
    # the position back where that layout was first seen (shifted by the scroll difference), so every path into a room
    # agrees on where it is. Off: positions only stay continuous.
    stitch: bool = False
    # Mutual-reachability places: 32-pixel scroll blocks merge into one group once play has moved both ways between
    # them; a place is (group, player part). One-way drops and locked doors stay group borders.
    place_groups: bool = False
    hand_inventory: bool = True  # diagnostic: False drops items, tanks and missiles from hand-made places


def location(memory, settings):
    """Which room and roughly where in it."""
    return (area_of(memory), int(memory[MAP_Y]), int(memory[MAP_X]),
            int(memory[ROOM_X]) // settings.block_size, int(memory[ROOM_Y]) // settings.block_size)


def hand_made_place(memory, settings):
    """Where (see location) and progress counters."""
    if not settings.hand_inventory:
        return location(memory, settings)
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


def uses_picture(settings):
    return settings.place_scheme.startswith("screen:") or settings.pixel_scroll


PIXEL_SHIFT_MOST, STATUS_ROWS, POOR_MATCH = 16, 40, 0.5  # status bars usually sit in the top rows; they don't scroll


def profile_shift(a, b):
    """(shift in pixels that best lines up profile b with profile a, how poor that best match is: 0 perfect, 1 none)."""
    a, b = a - a.mean(), b - b.mean()
    errors = [np.mean((a[max(0, d):len(a) + min(0, d)] - b[max(0, -d):len(b) + min(0, -d)]) ** 2)
              for d in range(-PIXEL_SHIFT_MOST, PIXEL_SHIFT_MOST + 1)]
    best = int(np.argmin(errors))
    return best - PIXEL_SHIFT_MOST, errors[best] / max(np.mean(a ** 2) + np.mean(b ** 2), 1e-9)


def pixel_move(previous_gray, gray):
    """How far the background moved between two frames (x, y), or (0, 0) for a cut (no good match)."""
    old, new = previous_gray[STATUS_ROWS:], gray[STATUS_ROWS:]
    (dx, poor_x), (dy, poor_y) = profile_shift(old.mean(axis=0), new.mean(axis=0)), profile_shift(old.mean(axis=1), new.mean(axis=1))
    return (0, 0) if max(poor_x, poor_y) > POOR_MATCH else (dx, dy)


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


def player_values(emulator, state, memory, settings):
    """The player's position values: the player bytes, or with player_y_sprite (x byte, y of the nearest sprite)."""
    values = [int(memory[int(b)]) for b in settings.player_bytes.split(",") if b]
    if settings.player_y_sprite and values:
        sprites = np.frombuffer(emulator.block(state, "SPRT"), np.uint8).reshape(64, 4)
        sprites = sprites[sprites[:, 0] < 0xEF]
        screen_x = (values[0] - emulator.scroll(state)[0]) % 256 if settings.player_x_scrolled else values[0]
        height = int(sprites[np.abs(sprites[:, 3].astype(int) - screen_x).argmin(), 0]) if len(sprites) else 0
        values = [values[0], height]
    return tuple(values)


RULER_TRIES, RULER_SIZES = 50, (8, 256)
_ruler = {}  # per worker process: room -> recent (|dx|, |dy|) of tries started in it


def ruler_size(room):
    """(x size, y size) of this room's cells: a power of two near the typical travel of a try started in it."""
    moves = _ruler.get(room)
    if not moves:
        return (32, 32)
    typical = np.median(np.array(moves), axis=0)
    return tuple(int(min(max(2 ** round(np.log2(max(t, 1))), RULER_SIZES[0]), RULER_SIZES[1])) for t in typical)


def ruler_place(world):
    room = tuple(w // 256 for w in world)
    size = ruler_size(room)
    return ("ruler",) + room + tuple(w // s for w, s in zip(world, size)) + size


COMPASS = [(dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if (dx, dy) != (0, 0)]


def world_position(camera, scroll, memory, settings):
    """The player's position in the world: the dead-reckoned camera plus where the player is on screen."""
    on_screen = [int(memory[int(b)]) for b in settings.player_bytes.split(",") if b][:2]
    if settings.player_x_scrolled:
        scrolled = [True, not settings.player_y_screen]
        on_screen = [(v - s) % r if on else v for v, s, r, on in zip(on_screen, scroll, (256, 240), scrolled)]
    return tuple(c + o for c, o in zip(camera, on_screen + [0] * (2 - len(on_screen))))


def player_look(emulator, state, memory, settings):
    """Which tile groups the sprites right around the player use (Settings.player_look)."""
    on_screen = [int(memory[int(b)]) for b in settings.player_bytes.split(",") if b][:2]
    if len(on_screen) < 2:
        return ()
    scroll = emulator.scroll(state)
    if settings.player_x_scrolled:
        on_screen[0] = (on_screen[0] - scroll[0]) % 256
        if not settings.player_y_screen:
            on_screen[1] = (on_screen[1] - scroll[1]) % 240
    sprites = np.frombuffer(emulator.block(state, "SPRT"), np.uint8).reshape(64, 4)
    near = sprites[(sprites[:, 0] < 0xEF) & (np.abs(sprites[:, 3].astype(int) - on_screen[0]) <= 12)
                   & (np.abs(sprites[:, 0].astype(int) - on_screen[1]) <= 24)]
    return (tuple(sorted({int(t) >> 4 for t in near[:, 1]})),)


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




def moved(position, previous_scroll, scroll, block, cut=CUT):
    """position plus the camera's move between two scroll readings, each axis taken the short way round. A jump
    (see CUT) isn't travel: it moves position only by the jump's remainder modulo block, which keeps position and scroll
    in step modulo block (travelled relies on that) and keeps position continuous across a room change."""
    def step(p, q, s, r):
        move = (s - q + r // 2) % r - r // 2
        return p + (move if abs(move) <= cut else (move + block // 2) % block - block // 2)
    return tuple(step(p, q, s, r) for p, q, s, r in zip(position, previous_scroll, scroll, SCROLL_RANGE))


def scroll_place(position, settings):
    block = scroll_block(settings)
    return ("scroll",) + tuple(p // block for p in position)


def place_of_state(emulator, state, settings):
    """The place of a stored state with no history; a screen scheme draws one more frame from it to see the picture."""
    if settings.place_scheme.startswith("scroll:"):
        extras = Extras(emulator, settings, Path(settings.reference_state).read_bytes() if settings.reference_state else state)
        return (scroll_place(emulator.scroll(state), settings) + player_part(player_values(emulator, state, emulator.view(state), settings), settings)
                + extras.part(state, emulator.view(state), extras.start(("start",))))
    if not uses_picture(settings):
        return hand_made_place(emulator.view(state), settings)
    emulator.load(state)
    emulator.run(0, 1, picture=True)
    return screen_place((), emulator.gray(), settings)[0]


def room_of(place):
    """The coarse part of a place: what record places (novel_values) and layer rules count as one room."""
    if place[0] == "record":
        return place[1]
    if place[0] in ("compass", "ruler", "room"):
        return place[:3]
    return place if place[0] in ("screen", "scroll", "radius", "split", "group") else tuple(place[:3])


@dataclass
class Segment:
    """What one stretch of random buttons found: {place: (state, path length from the start, supplies)} for
    places that were new, or reached by a visit no kept visit beats (see beats)."""
    start: int  # archive index it started from
    found: dict
    progress: Progress
    frames: int
    gaps: list  # for each new place, steps since the previous new place (or since the segment began)
    actions: bytes  # index into controls.actions(Settings.turbo) for every step, so it can be replayed exactly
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


IDLE_STEPS = 30  # Settings.start_when_idle: steps of the same bytes changing before START (a game over idled at once)
RARE_CHANGE_RATE = 0.002  # bytes changing on fewer steps than this count as rarely changing (see novel_values)
DOMINANCE = 2  # with room_rarity: progress's direction must lead the other at least this many times over
ROOM_WARMUP_STEPS = 500  # with Settings.room_rarity: steps watched in a room before its change rates are trusted
_last_values = {}  # per worker process, with room_rarity: (room, byte) -> its value the last time it changed there
_room_changes = {}  # per worker process, with room_rarity: room -> (how often each byte changed there, steps watched)
WARMUP_STEPS = 2000  # steps a worker watches before it trusts its change rates
_change_counts, _steps_watched = None, 0  # per worker process: how often each memory byte changed
_milestone_bytes, _milestone_values, _not_milestones = set(), {}, set()  # per worker process (Settings.milestones)
_poke_share = None
_inventory, _ability_tested = [], set()  # per worker process: learned inventory bytes, bytes already tested
ABILITY_RATE, ABILITY_SHARE, ABILITY_ROLLOUTS, ABILITY_STEPS = 0.001, 0.25, 12, 60
# Evidence over time (Settings.ability_evidence): a byte is retested at new places, at most ABILITY_TESTS times,
# ABILITY_GAP steps apart; adopted once its best loss reaches ABILITY_ADOPT without ever collapsing reach (a reset that
# loses more than ABILITY_COLLAPSE broke the game: not an ability).
ABILITY_TESTS, ABILITY_GAP, ABILITY_ADOPT, ABILITY_COLLAPSE = 8, 500, 0.08, 0.8
ABILITY_WATCH, ABILITY_RARE, ABILITY_STANDOUT = 20000, 0.0005, 2.0  # judge rarity over a long window; adopt only a byte
# whose best score is at least ABILITY_STANDOUT times every other candidate's (one clear winner, not a fixed bar)
_ability_evidence = {}  # byte -> [losses], plus the step of its last test
INVENTORY_VALUES = 4  # inventory takes few values; a byte seen taking more is a state, and leaves the inventory
_inventory_values = {}
_candidate_bytes = set()
_bits_cleared = None  # per worker process: every bit ever seen going 1 -> 0 (Settings.item_bits)
_bits_first_set = None  # per worker process: step each bit was first seen set (vs the warm-up reference), or -1
ITEM_PERSIST = 5000  # steps a bit must stay set, never cleared anywhere, before it counts: toggles drop out first


def _matters_loose(b):
    """Poking b changes the future at all (5%+ of saves): bytes that never matter can't be abilities."""
    global _poke_share
    if _poke_share is None:
        _poke_share = np.load("cache/poke_share.npy") if Path("cache/poke_share.npy").exists() else np.ones(2048 + 8192)
    return _poke_share[b] >= 0.05


def _reach_set(emulator, state, settings, seed, carry):
    """The (player x, player y, screen) positions random play reaches from state; its frames count as probes."""
    rng, buttons, seen = np.random.default_rng(seed), actions(settings.turbo), set()
    player = [int(b) for b in settings.player_bytes.split(",") if b][:2]
    for _ in range(ABILITY_ROLLOUTS):
        emulator.load(state)
        action = rng.integers(pickable(buttons))
        for _ in range(ABILITY_STEPS):
            if rng.random() > 0.9:
                action = rng.integers(pickable(buttons))
            emulator.run(buttons[action], FRAMES_PER_STEP)
            now = emulator.save()
            view = emulator.view(now)
            seen.add(tuple(int(view[b]) // 8 for b in player) + tuple(s // 64 for s in emulator.scroll(now)))
    carry["probe_frames"] += ABILITY_ROLLOUTS * ABILITY_STEPS * FRAMES_PER_STEP
    return seen


def ability_share(emulator, state, byte, earlier, settings, carry, seed):
    """The share of positions random play reaches from state that it loses with byte reset to its earlier value."""
    reset = bytearray(state)
    reset[int(emulator.state_offsets([byte])[0])] = earlier
    base, without = _reach_set(emulator, state, settings, seed, carry), _reach_set(emulator, bytes(reset), settings, seed, carry)
    # Asymmetric: ground the current value opens that the reset never reaches, minus the reverse. An item opens ground;
    # an enemy or object state just shifts reach around both ways.
    return (len(base - without) - len(without - base)) / max(len(base), 1)


def _matters_bytes():
    share = np.load("cache/poke_share.npy") if Path("cache/poke_share.npy").exists() else None
    return None if share is None else np.where(share >= 0.5, 255, 0).astype(np.uint8)


_matters_mask = _matters_bytes()


def _matters(b):
    """Whether poking byte b changes the future in at least half the saves (per-game cache/poke_share.npy, see
    checks/poke_check.py): inventory does; one-way junk flags mostly don't."""
    global _poke_share
    if _poke_share is None:
        _poke_share = np.load("cache/poke_share.npy") if Path("cache/poke_share.npy").exists() else np.ones(2048 + 8192)
    return _poke_share[b] >= 0.5
MILESTONE_VALUES = 3  # a byte taking more values than this is a counter or a state, not inventory
MILESTONE_RATE = 1e-4  # inventory changes far more rarely than doors or enemy states (which change in every room)
_reference_memory = None
_records = {}  # per worker process: (room, byte) -> (lowest, highest, went down, went up, records), for novel_values
PROGRESS_RECORDS = 3  # one-way records a byte must set in a room before its records count (junk bytes stop sooner)


_layouts = {}  # per worker process: background layout checksum -> (position, scroll) when first seen, for Settings.stitch


def stitched(position, scroll, nametable, block):
    """Where position belongs after a camera jump: where this layout was first seen, moved by the scroll since then,
    kept in step with scroll modulo block (travelled relies on that)."""
    key = zlib.crc32(nametable)
    if key not in _layouts:
        _layouts[key] = (position, scroll)
        return position
    seen_position, seen_scroll = _layouts[key]
    from_seen = moved(seen_position, seen_scroll, scroll, block)
    # The position nearest the remembered one that has the same remainder modulo block as the current one.
    return tuple(f + (p - f + block // 2) % block - block // 2 for f, p in zip(from_seen, position))


_moves, _group_of = set(), {}  # per worker process: block-to-block moves seen, and union-find parents of blocks


def group(block):
    while _group_of.get(block, block) != block:
        _group_of[block] = _group_of.get(_group_of[block], _group_of[block])
        block = _group_of[block]
    return block


def saw_move(a, b):
    """Records a move between blocks; once both directions have been seen, the two blocks' groups merge."""
    if a != b:
        _moves.add((a, b))
        if (b, a) in _moves:
            ra, rb = group(a), group(b)
            if ra != rb:
                _group_of[max(ra, rb)] = min(ra, rb)


SPLIT_LEVELS = 4  # a split place's block is the scheme's block times 1, 2, 4 or 8
_crowding = {}  # per worker process: steps landed in each split cell (level, coordinates), for Settings.place_split


def split_cell(position, values, settings, level):
    player = tuple(v // (player_step(settings) << level) for v in values)
    return ("split", level) + tuple(p // (scroll_block(settings) << level) for p in position) + player


@functools.cache
def grids(settings):
    """The (scroll block, player step) of each grid a save is filed under (see place_grids and place_levels)."""
    if settings.place_grids:
        return tuple(tuple(int(v) for v in grid.split("x")) for grid in settings.place_grids.split(","))
    return tuple((scroll_block(settings) << level, player_step(settings) << (level if settings.level_player else 0))
                 for level in range(settings.place_levels))


def ancestors(place, extra):
    """The coarser cells (level, coordinates) a split place sits inside, itself included."""
    level, cell = place[1], place[2:len(place) - len(extra)]
    return [(level + up,) + tuple(c >> up for c in cell) for up in range(SPLIT_LEVELS - level)]


def split_place(position, values, settings, crowding):
    """The finest cell, coarse to fine, whose parent has earned a split (play landed there Settings.place_split times)."""
    level = SPLIT_LEVELS - 1
    while level > 0 and crowding.get(split_cell(position, values, settings, level)[1:], 0) >= settings.place_split:
        level -= 1
    return split_cell(position, values, settings, level)


def nearest_center(feature, centers, radius):
    """Index of the nearest center within radius (L-infinity), or None. centers: [n, d] array."""
    if not len(centers):
        return None
    distance = np.abs(centers - feature).max(axis=1)
    best = int(distance.argmin())
    return best if distance[best] <= radius else None


def style_values(style):
    """A style as floats. Stored as float16 bytes: a tuple of ~70 Python floats per save was 1.4 GB of a 1M-save archive
    (every try mutates its style, so none are shared); older checkpoints hold tuples."""
    return np.frombuffer(style, np.float16).astype(float) if isinstance(style, bytes) else np.asarray(style, float)


def explore(emulator, rng, settings, known, start, start_state, start_path_length, start_place, start_position=None, start_style=None):
    """known: the archive's kept visits per place (KnownPlaces)."""
    global _change_counts, _steps_watched, _records, _reference_memory
    # Milestones are measured against memory once warm-up ends, not power-on: many bytes are set once while the first
    # room loads, and against power-on they'd all look like new inventory.
    died = False
    emulator.load(start_state)
    stay = {tuple(int(v) for v in cell.split(",")) for cell in settings.stay.split(";") if cell}
    rare_values, changed = [], None
    found, progress, gaps = {}, Progress(), []
    previous_memory = None
    buttons = actions(settings.turbo)
    # Inherited styles (Settings.style_mutation): each try presses buttons with its start save's odds, mutated a little;
    # what it finds inherits them. Lineages whose style pays (e.g. rarely spending what they carry) spread by selection.
    # Macros (Settings.macros): button sequences mined from earlier tries, offered as extra choices; a chosen one plays
    # out step by step (pressed keeps single buttons, so routes replay as before).
    macros = _macros(settings)
    choices = pickable(buttons) + len(macros)
    style = None
    if settings.style_mutation:
        inherited = np.zeros(choices) if start_style is None else np.resize(style_values(start_style), choices)
        style = inherited + rng.normal(0, settings.style_mutation, choices)
        odds = np.exp(style - style.max())
        odds /= odds.sum()
    queued = []

    def pick():
        choice = rng.choice(choices, p=odds) if style is not None else rng.integers(choices)
        if choice >= pickable(buttons):
            queued.extend(macros[choice - pickable(buttons)])
            return queued.pop(0)
        return choice
    action = pick()
    stale = 0
    last_height = None
    idle_steps, last_changed = 0, None
    history = start_place[1] if start_place[0] == "screen" else ()
    scrolling = settings.place_scheme.startswith("scroll:")
    if scrolling:
        previous_scroll = emulator.scroll(start_state)
        position = start_position if start_position is not None else travelled(start_place, previous_scroll, settings)
        if settings.place_radius:
            width = 2 + len([b for b in settings.player_bytes.split(",") if b])  # scroll x, y, then the player bytes
            keys = list(dict.fromkeys(p[:1 + width] for p in known.radius_places))
            centers = np.array([k[1:] for k in keys], np.int64).reshape(len(keys), width)
        carry = _extras(emulator, settings).start(start_place)
        last_block = tuple(p // 32 for p in position)
        previous_gray = None
        previous_memory_for_bits = None
        item_count = 0
    start_world = None
    pressed = bytearray()
    repeat_probability = settings.repeat_probability - rng.random() * settings.repeat_spread
    # A share of tries runs long_try_factor times longer: pauses (an item jingle, a door) can outlast a normal try,
    # and a try that ends inside one finds nothing new, so the lineage would stop there.
    long = settings.long_try_share and rng.random() < settings.long_try_share  # off: draws nothing, so runs replay
    length = settings.steps_per_segment * (settings.long_try_factor if long else 1)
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
            if settings.start_when_idle:
                # The game is waiting (a game-over or title screen) when exactly the same bytes (its timers) change step
                # after step; in play the set keeps shifting. START is what such screens wait for, and in Metroid a game
                # over's continue was the only way out of Ridley's lair for the lineages that beat him.
                now_changed = full_memory != previous_memory
                idle_steps = idle_steps + 1 if last_changed is not None and np.array_equal(now_changed, last_changed) else 0
                last_changed = now_changed
            progress.see_change(previous_memory, full_memory)
            if settings.novel_values:
                changed_before = changed if changed is not None else np.zeros(len(full_memory), bool)
                changed = full_memory != previous_memory
                _change_counts = changed.astype(np.int64) if _change_counts is None else _change_counts + changed
                _steps_watched += 1
                if (settings.milestones or settings.item_bits or settings.abilities) and _reference_memory is None and _steps_watched >= WARMUP_STEPS:
                    _reference_memory = full_memory.copy()
                if _steps_watched > WARMUP_STEPS:
                    rare = np.flatnonzero(changed & (_change_counts < RARE_CHANGE_RATE * _steps_watched))
                    # Only isolated changes: a hit lowers hit points in one jump; moving things change step after step.
                    rare_values = [(int(b), int(full_memory[b])) for b in rare if not changed_before[b]]
        previous_memory = full_memory
        game_over = memory[GAME_MODE] == GAME_OVER
        died = died or game_over
        if (game_over and settings.stop_at_game_over) or (stay and (int(memory[MAP_Y]), int(memory[MAP_X])) not in stay):
            died = True
            break
        if scrolling:
            if settings.pixel_scroll:
                gray = emulator.gray(1)
                move = pixel_move(previous_gray, gray) if previous_gray is not None else (0, 0)
                position, previous_gray = tuple(p + m for p, m in zip(position, move)), gray
            scroll = emulator.scroll(state)
            jump = settings.stitch and any(min(abs(a - b), r - abs(a - b)) > CUT for a, b, r in zip(previous_scroll, scroll, SCROLL_RANGE))
            if not settings.pixel_scroll:
                position = moved(position, previous_scroll, scroll, scroll_block(settings), settings.scroll_cut)
            previous_scroll = scroll
            if jump:
                position = stitched(position, scroll, emulator.nametable(state), scroll_block(settings))
            probe_block = tuple(p // 32 for p in position)  # probe add-ons rerun only when this coarse block changes
            extra = _extras(emulator, settings).part(state, memory, carry, probe_block, position)
            if settings.item_bits:
                global _bits_cleared
                if previous_memory_for_bits is not None:
                    cleared = previous_memory_for_bits & ~full_memory
                    _bits_cleared = cleared if _bits_cleared is None else (_bits_cleared | cleared)
                previous_memory_for_bits = full_memory
                if _reference_memory is not None and _bits_cleared is not None:
                    global _bits_first_set
                    set_now = np.unpackbits(full_memory & ~_reference_memory)
                    if _bits_first_set is None:
                        _bits_first_set = np.full(set_now.shape, -1, np.int64)
                    _bits_first_set[(set_now == 1) & (_bits_first_set < 0)] = _steps_watched
                    settled = (_bits_first_set >= 0) & (_steps_watched - _bits_first_set >= ITEM_PERSIST)
                    allowed = settled & (np.unpackbits(_bits_cleared) == 0)
                    if _matters_mask is not None:
                        allowed &= np.unpackbits(_matters_mask) == 1
                    item_count = (zlib.crc32(np.flatnonzero(set_now & allowed).astype(np.int32).tobytes())
                                  if settings.item_bits_identity else int((set_now & allowed).sum()))
                    extra = extra + ((item_count,) if not settings.item_bits_coarse else ())
                else:
                    item_count = 0
                    extra = extra + ((0,) if not settings.item_bits_coarse else ())
            if settings.abilities and settings.ability_evidence and _reference_memory is not None:
                candidates = [b for b in _candidate_bytes if b not in _inventory and full_memory[b] != _reference_memory[b]]
                for b, value in rare_values:
                    if (value != _reference_memory[b] and _matters_loose(b) and _steps_watched >= ABILITY_WATCH
                            and _change_counts[b] <= ABILITY_RARE * _steps_watched):
                        _candidate_bytes.add(b)
                for b in list(_candidate_bytes):  # a byte that turns out to change often stops being a candidate
                    if _change_counts[b] > ABILITY_RARE * _steps_watched:
                        _candidate_bytes.discard(b)
                        _ability_evidence.pop(b, None)
                for b in candidates:
                    losses, last = _ability_evidence.setdefault(b, ([], -ABILITY_GAP))
                    if len(losses) >= ABILITY_TESTS or _steps_watched - last < ABILITY_GAP:
                        continue
                    losses.append(ability_share(emulator, state, b, int(_reference_memory[b]), settings, carry, len(losses)))
                    _ability_evidence[b] = (losses, _steps_watched)
                    emulator.load(state)
                    if max(losses) >= ABILITY_COLLAPSE:
                        _ability_evidence[b] = ([1.0] * ABILITY_TESTS, _steps_watched)  # broke the game: never adopt
                    elif (max(losses) >= ABILITY_ADOPT and b not in _ability_tested
                          and all(max(losses) >= ABILITY_STANDOUT * max(other) for c, (other, _) in _ability_evidence.items()
                                  if c != b and other and max(other) < ABILITY_COLLAPSE)):
                        _ability_tested.add(b)  # adopted once; leaves for good if it takes too many values
                        _inventory.append(b)
                        print(f"learned inventory byte {b} after {len(losses)} tests (best loss {max(losses):.0%})", flush=True)
                for b in list(_inventory):
                    _inventory_values.setdefault(b, set()).add(int(full_memory[b]))
                    if len(_inventory_values[b]) > INVENTORY_VALUES:
                        _inventory.remove(b)
                extra = extra + tuple(int(full_memory[b]) for b in _inventory)
            elif settings.abilities and _reference_memory is not None:
                for b, value in rare_values:
                    if (b in _ability_tested or value == _reference_memory[b] or not _matters_loose(b)
                            or _change_counts[b] > ABILITY_RATE * _steps_watched):
                        continue
                    _ability_tested.add(b)
                    if all(ability_share(emulator, state, b, int(_reference_memory[b]), settings, carry, seed) >= ABILITY_SHARE
                           for seed in (b, b + 7919)):
                        _inventory.append(b)
                        print(f"learned inventory byte {b} (value {value}, warm-up value {int(_reference_memory[b])})", flush=True)
                    emulator.load(state)
                for b in list(_inventory):
                    _inventory_values.setdefault(b, set()).add(int(full_memory[b]))
                    if len(_inventory_values[b]) > INVENTORY_VALUES:
                        _inventory.remove(b)
                extra = extra + tuple(int(full_memory[b]) for b in _inventory)
            if settings.milestones and _reference_memory is not None:
                # Inventory-like bytes only: rare, never seen back at their start value, few distinct values.
                for b, value in rare_values:
                    if b in _not_milestones or _change_counts[b] > MILESTONE_RATE * _steps_watched + 1 or not _matters(b):
                        continue
                    seen = _milestone_values.setdefault(b, set())
                    seen.add(value)
                    if value == _reference_memory[b] or len(seen) > MILESTONE_VALUES:
                        _not_milestones.add(b)
                        _milestone_bytes.discard(b)
                    else:
                        _milestone_bytes.add(b)
                milestone_count = sum(int(full_memory[b] != _reference_memory[b]) for b in _milestone_bytes)
            else:
                milestone_count = 0
            if settings.milestones:
                if not settings.milestone_holdings:
                    extra = extra + (milestone_count,)
            values = player_values(emulator, state, memory, settings)
            if settings.inventory_bytes:
                extra = extra + tuple(int(memory[int(b)]) for b in settings.inventory_bytes.split(","))
            if settings.player_look:
                extra = extra + player_look(emulator, state, memory, settings)
            if settings.player_world:
                values, at = (), world_position(position, emulator.scroll(state), memory, settings)
            else:
                at = position
            place = scroll_place(at, settings) + player_part(values, settings) + extra
            if settings.place_groups:
                block = tuple(p // 32 for p in position)
                saw_move(last_block, block)
                last_block = block
                place = ("group", group(block)) + player_part(values, settings) + extra
            if settings.place_split:
                place = split_place(position, values, settings, _crowding) + extra
                for ancestor in ancestors(place, extra):
                    _crowding[ancestor] = _crowding.get(ancestor, 0) + 1
            if settings.place_radius:
                feature = np.array(tuple(position) + values, np.int64)
                nearest = nearest_center(feature, centers, settings.place_radius)
                if nearest is None:
                    keys.append(("radius",) + tuple(int(v) for v in feature))
                    centers = np.vstack([centers, feature])
                    nearest = len(keys) - 1
                place = keys[nearest] + extra
            # What's carried (Settings.coarse_holdings) as a coarse dimension: arriving somewhere old with more is new.
            carried = (tuple(int(memory[int(b)]).bit_length() for b in settings.carried_bytes.split(",")) if settings.carried_bytes
                       else tuple(int(h).bit_length() for h in supplies(memory, settings))) if settings.coarse_holdings else ()
            # Each place starts with its room, the screen it's on (SCREEN px of the world): what records, focus and
            # room order count as one room, as a hand-made place's map cell is.
            room = ("room",) + tuple(p // SCREEN for p in at)
            levels = [room + (level,) + tuple(p // block for p in at) + tuple(v // step for v in values) + extra
                      + ((item_count,) if settings.item_bits_coarse and level == len(grids(settings)) - 1 else ())
                      + (carried if level >= len(grids(settings)) - settings.coarse_holdings else ())
                      for level, (block, step) in enumerate(grids(settings))] if len(grids(settings)) > 1 else [place]
        elif uses_picture(settings):
            place, history = screen_place(history, emulator.gray(), settings)
        else:
            place = hand_made_place(memory, settings)
        place += (zlib.crc32(emulator.nametable(state)),) if settings.place_nametable else ()
        length = start_path_length + step + 1
        held = supplies(memory, settings)
        if scrolling and settings.milestones and settings.milestone_holdings:
            held = held + (milestone_count,)
        offers = [(offered, held) for offered in (levels if scrolling else [place])]
        if scrolling and settings.ruler:
            world = world_position(position, emulator.scroll(state), memory, settings)
            if start_world is None:
                start_world = world
            offers = [(ruler_place(world) + extra, held)]
        if scrolling and settings.compass:
            world = world_position(position, emulator.scroll(state), memory, settings)
            room = tuple(w // 256 for w in world)
            offers = [(("compass",) + room + (d,), held + (dx * world[0] + dy * world[1],)) for d, (dx, dy) in enumerate(COMPASS)]
        if settings.settled_saves and scrolling:
            # Only saves where the player's height held still for a step (standing, not mid-jump): the top of a jump
            # looks like progress but can't be built on.
            height = int(memory[int(settings.player_bytes.split(",")[-1])]) if settings.player_bytes else None
            if height != last_height:
                offers = []
            last_height = height
        new = False
        for offered, offered_held in offers:
            new = new or (offered not in known and offered not in found)
            rivals = known.get(offered, []) + ([(found[offered][2], found[offered][1])] if offered in found else [])
            if not any(beats(rival, (offered_held, length)) for rival in rivals):
                found[offered] = (state, length, offered_held, tuple(position) if scrolling else None)
        if new:
            gaps.append(stale + 1)
            stale = 0
        else:
            stale += 1
            if settings.stale_steps is not None and stale >= settings.stale_steps:
                break
        if settings.novel_values:
            # Records need a room-sized grouping to pile up (PROGRESS_RECORDS one-way records per room). For dead-reckoning
            # places that's the screen-sized block of the position, not the (much finer) place itself.
            room = ("screen",) + tuple(p // 256 for p in position) if scrolling and settings.screen_rooms else room_of(place)
            if settings.room_rarity and changed is not None:
                # Rarity judged in this room: a boss's health byte is a shared enemy slot that changes all over the map,
                # so globally it isn't rare and his fight never set records.
                counts, seen = _room_changes.get(room, (np.zeros(len(changed), np.int64), 0))
                counts, seen = counts + changed, seen + 1
                _room_changes[room] = (counts, seen)
                rate = settings.room_rarity_rate or RARE_CHANGE_RATE
                rare_values = ([(int(b), int(full_memory[b])) for b in np.flatnonzero(changed & (counts < rate * seen))
                                if not changed_before[b]] if seen > ROOM_WARMUP_STEPS else [])
            for b, value in rare_values:
                low, high, went_down, went_up, count = _records.get((room, b), (value, value, False, False, 0))
                record = value < low or value > high
                if settings.room_rarity:
                    # Dominant direction: went_down / went_up count this room's jumps each way, and progress is whichever
                    # way it jumps more (a boss that heals still counts; one-way-only would drop him).
                    last = _last_values.get((room, b), value)
                    went_down, went_up = went_down + (value < last), went_up + (value > last)
                    _last_values[(room, b)] = value
                    down = went_down > went_up
                    one_way = max(went_down, went_up) >= DOMINANCE * min(went_down, went_up) + 1  # a clear lead, not a coin flip
                else:
                    went_down, went_up = went_down or value < low, went_up or value > high
                    down, one_way = went_down, went_down != went_up
                count += record
                # A save matching the record is offered too, under the same place, so the keep rule (beats) swaps in
                # one that got there holding more: the cheapest way to each level of progress.
                at_record = value <= low if down else value >= high
                if at_record and one_way and count >= PROGRESS_RECORDS:
                    value_place = ("record", room, b, value)
                    rivals = known.get(value_place, []) + ([(found[value_place][2], found[value_place][1])] if value_place in found else [])
                    if not any(beats(rival, (held, length)) for rival in rivals):
                        found[value_place] = (state, length, held, tuple(position) if scrolling else None)
                _records[(room, b)] = (min(low, value), max(high, value), went_down, went_up, count)
            rare_values = []
        if step % PROGRESS_SAMPLE_EVERY == 0:
            progress.see(emulator.memory(state), emulator.nametable(state))
    if scrolling and settings.ruler and start_world is not None:
        end_world = world_position(position, emulator.scroll(state), memory, settings)
        moves = _ruler.setdefault(tuple(w // 256 for w in start_world), [])
        moves.append(tuple(abs(e - s) for e, s in zip(end_world, start_world)))
        del moves[:-RULER_TRIES]
    probe_frames = carry["probe_frames"] if scrolling else 0  # probes are play too: they count toward the budget
    return Segment(start, found, progress, (step + 1) * FRAMES_PER_STEP + probe_frames, gaps, bytes(pressed), zlib.crc32(start_state),
                   died, None if style is None else np.asarray(style, np.float16).tobytes())


_worker_extras = None  # per worker process: the place add-ons (they precompute weights once)
_worker_macros = None


def _macros(settings):
    """The mined macros (lists of action indices, one per step) named by Settings.macros, loaded once per worker."""
    global _worker_macros
    if _worker_macros is None:
        _worker_macros = json.loads(Path(settings.macros).read_text()) if settings.macros else []
    return _worker_macros


def _extras(emulator, settings):
    global _worker_extras
    if _worker_extras is None:
        reference = Path(settings.reference_state).read_bytes() if settings.reference_state else emulator.save()
        _worker_extras = Extras(emulator, settings, reference)
    return _worker_extras


class KnownPlaces:
    """
    The archive's kept visits per place, as a worker needs them. Places are keyed by hash (every worker holds a copy, and
    a 1.4M-place archive's tuples took ~0.8 GB each), and a visit a later one beats is dropped, as the archive drops it.
    """

    def __init__(self):
        self._visits, self.radius_places = {}, {}

    def add(self, place, visit):
        key = hash(place)
        self._visits[key] = [kept for kept in self._visits.get(key, []) if not beats(visit, kept)] + [visit]
        if place[0] == "radius":
            self.radius_places[place] = None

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
    # A reader thread takes tasks off the pipe as they arrive: with --prefetch the main process sends the next task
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
