"""
The camera's position as a game itself keeps it in its memory (--game-position), in place of dead reckoning (reckoning.py): which bytes, and
where they say a save stands. A function of the save alone, so nothing adds up and nothing drifts.

Along an axis it is page * screen + fine. page: a byte that steps by a fixed amount for each screen, less a lead of one screen where some byte
says the game names the screen it scrolls towards. fine: the byte that holds the scroll (none in a game that only flips from screen to screen).
Along an axis whose screens the camera never crosses it is the scroll. Two places can have one position (a cave under its door, the next
level): the layer bytes tell them apart.
"""
import dataclasses
import functools
import itertools
import math
import json
import operator
import zlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np

import game
from nes import SCREEN_SIZE, player_indices
from controls import CONSOLE
from reckoning import Flips, Reckoning, within_a_screen

PATCHES = 1 << 14  # layers are laid out as patches of one map, this many each way: a position still fits 32 bits (viewer/queries.py)
PATCH = 256  # screens a patch is wide and high: all a page byte can count


@dataclass(frozen=True)
class Axis:
    """One axis: its page byte and what a screen adds to it, its fine byte; the byte that says when the page runs a screen ahead, and by its
    value how far."""
    page: int
    step: int
    fine: int = None
    flag: int = None
    lead: tuple = ()  # (value, screens ahead)

    def read(self, memory, size, scroll):
        """(page, fine) from memory (anything indexed by byte)."""
        fine = scroll % size if self.fine is None else int(memory[self.fine]) % size
        page = int(memory[self.page])
        for value, screens in self.lead if self.flag is not None else ():
            page = page - self.step * screens * ((memory[self.flag] == value) & (fine > 0))
        return page, fine


@dataclass(frozen=True)
class Model:
    axes: tuple  # (across, down): an Axis each, or None where the camera was never seen crossing a screen
    layer: tuple = ()  # bytes

    def text(self):
        return json.dumps(dataclasses.asdict(self), sort_keys=True)

    def locate(self, memory, scroll):
        """(camera, whether it is known): the camera's position along each axis, layers left out, from memory and the hardware
        scroll. Not known while a game that keeps no scroll is between two screens."""
        (across, known_across), (down, known_down) = (self.along(k, memory, s) for k, s in enumerate(scroll))
        return (across, down), known_across & known_down

    def along(self, k, memory, scroll):
        """locate's answer for axis k alone."""
        axis, size = self.axes[k], SCREEN_SIZE[k]
        if axis is None:
            return scroll % size, True
        page, fine = axis.read(memory, size, scroll)
        across, down = self.axes
        if across and down and across.page == down.page:  # one byte holds the row and the column
            tall = max(abs(across.step), abs(down.step))
            page = page if abs(axis.step) == tall else page % tall
        return page // axis.step * size + fine, axis.fine is not None or scroll % size == 0

    def position(self, memory, scroll):
        """(the camera's position in the world, whether it is known): locate's, on the layer's own patch of the map."""
        camera, known = self.locate(memory, scroll)
        return tuple(c + begins for c, begins in zip(camera, self.patch(tuple(int(memory[b]) for b in self.layer)))), known

    def patch(self, values):
        """Where the layer that the layer bytes' values name begins, along each axis."""
        return _patch(values) if self.layer else (0, 0)


@functools.lru_cache(maxsize=4096)
def _patch(values):
    number = zlib.crc32(bytes(values))
    return tuple(part % PATCHES * PATCH * size for part, size in zip((number, number // PATCHES), SCREEN_SIZE))


@functools.lru_cache(maxsize=4)
def read(text):
    """The model a text holds (Model.text), None for ""."""
    if not text:
        return None
    held = json.loads(text)
    axis = lambda a: a and Axis(**a | {"lead": tuple(map(tuple, a["lead"]))})
    return Model(tuple(map(axis, held["axes"])), tuple(held["layer"]))


def stored_file():
    """Where a game's folder keeps its model, and which run it was found in."""
    return Path(__file__).with_name(game.current_name()) / "position.txt"


def named(option):
    """The text of the model --game-position names: itself, or the game's stored one."""
    if option == "stored":
        if not stored_file().exists():
            raise SystemExit(f"{game.current_name()} has no stored position bytes: play without --game-position")
        option = stored_file().read_text()
    try:
        return "" if not option else read(option).text()
    except (ValueError, KeyError, TypeError) as why:
        raise SystemExit(f"--game-position takes a model like the one in zelda/position.txt, or stored, not {option!r} ({why})")


def scroll_at(text, position, scroll):
    """The scroll a position goes with (nes.place, nes.world_position) under Settings.game_position text: the game's own, which can be a step
    ahead of the picture chip's."""
    return tuple(p % size for p, size in zip(position, SCREEN_SIZE)) if text else scroll


def followed(settings, emulator, state, position, anchors=None):
    """What follows the camera from a save that stands at position: by the game's own bytes when the run was given them, else by dead reckoning
    (anchors: its looks). Stepped on state by state; a copy goes on by itself."""
    model = read(settings.game_position)
    anchors, player = {} if anchors is None else anchors, player_indices(settings.player_bytes)
    if model:
        return Follower(model, player, emulator, state)
    return Reckoning(emulator, state, position, anchors) if CONSOLE.SCROLLS else Flips(emulator, state, position, anchors, player)


class Follower:
    """What reckoning.Reckoning is, by the game's own bytes: where a try is at each step, and whether a save may be kept there (sure). Every step
    asks and few bring anything new, so each axis is worked out once for all steps that hold the same bytes.

    No save is kept after the layer changed until the player has moved: Zelda's song, which tells its caves apart, also
    stops at a death, so every spot looked new to a dying player (38% of a run's live saves)."""

    new_anchors = {}  # it needs no looks

    def __init__(self, model, player, emulator, state):
        self.respawned_at = None  # the step (from 0) at which a try that had waited stood far off at once (_notice_respawn)
        self._model, self._scroll_of = model, emulator.scroll
        self._across, self._down = _remembered(model)
        parts = [*map(_bytes_of, model.axes), model.layer, player]
        ends = np.cumsum([1, *map(len, parts)]).tolist()
        self.reads = np.concatenate(parts).astype(int).tolist()
        self._parts = tuple(itertools.starmap(slice, itertools.pairwise(ends)))
        self._held = operator.itemgetter(0, *emulator.state_offsets(self.reads).tolist())  # with the state's first byte: a tuple even of one
        held, (_, _, layer, stands) = self._held(state), self._parts
        self._arrived, self._layer, self._stands = True, held[layer], held[stands]
        self._steps, self._lost_at = -1, None
        self.step(state)

    @property
    def patience(self):
        """As Reckoning's. Without bytes for where the player stands, he has arrived a step after the layer changed."""
        return math.inf if self._arrived or self._stands else 0

    def stood(self, steps):
        self._steps += steps

    def lose(self):
        """The game waited (a game over, a title screen, a menu). Its bytes go on saying where the try is."""
        if self._lost_at is None:
            self._lost_at = self._stood_at = self._on_the_map()
            self._stood_as = self._stands

    def step(self, state):
        held, scroll = self._held(state), self._scroll_of(state)
        across, down, layer, stands = self._parts
        layer, stands = held[layer], held[stands]
        self._arrived = layer == self._layer and (self._arrived or stands != self._stands or not stands)
        self._layer, self._stands = layer, stands
        x, scroll_x, known_x = self._across(held[across], layer, scroll[0])
        y, scroll_y, known_y = self._down(held[down], layer, scroll[1])
        self.position, self.scroll, self.sure = (x, y), (scroll_x, scroll_y), known_x and known_y and self._arrived
        if self._lost_at and self.sure:
            self._notice_respawn()
        self._steps += 1

    def _on_the_map(self):
        """position without the layer's patch: a cave is where its door is."""
        return tuple(p - begins for p, begins in zip(self.position, self._model.patch(self._layer)))

    def _notice_respawn(self):
        """A game over puts the player somewhere else at once. After any other wait he first moves on from where he stood, and a leap after that is a
        door's: a Zelda dungeon's map has numbers of its own."""
        here = self._on_the_map()
        leapt = not within_a_screen(here, self._stood_at) and not within_a_screen(here, self._lost_at)
        if leapt and self.respawned_at is None:
            self.respawned_at = self._steps
        if leapt or self._stands != self._stood_as:
            self._lost_at = None
        self._stood_at = here


def _bytes_of(axis):
    return [b for b in (axis.page, axis.fine, axis.flag) if b is not None] if axis else []


@functools.lru_cache(maxsize=4)
def _remembered(model):
    """For each axis of model, (its bytes' values, the layer's, the scroll) -> (position, the scroll it goes with, whether it is known)."""
    def along(k, values, layer, scroll):
        camera, known = model.along(k, dict(zip(_bytes_of(model.axes[k]), values)), scroll)
        position = camera + model.patch(layer)[k]
        return position, position % SCREEN_SIZE[k], known
    return tuple(functools.lru_cache(maxsize=1 << 14)(functools.partial(along, k)) for k in range(2))
