"""
Dead reckoning: where the camera is in the world, from the picture chip's scroll alone. A try's moves add up (moved), and what the
screen shows where the camera settles or stops is held against the looks seen before (recognise).
"""
from collections import ChainMap
import math

import game
from nes import BLOCK, SCREEN_SIZE

GAME = game.current()

SCROLL_RANGE = tuple(2 * s for s in SCREEN_SIZE)  # the picture chip scrolls over two name tables each way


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
    in step modulo block (nes.position_of relies on that) and keeps position continuous across a room change."""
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


class Reckoning:
    """Where a try is, step by step from its start save: position (the camera's in the world), scroll (the hardware's), and whether
    that is sure: between a jump and its settle, or while the try is lost, no save is kept."""

    def __init__(self, emulator, state, position, anchors):
        """anchors: look -> origin (recognise), shared by the worker's tries."""
        self.emulator, self.anchors = emulator, anchors
        self.position, self.scroll, self.sure = position, emulator.scroll(state), True
        self.new_anchors = {}  # what this try added to anchors
        self.respawned_at = None  # the step (from 0) at which a known look re-placed the try far from where it went lost
        self._steps = self._settling = self._still = 0
        self._lost, self._lost_at = False, None  # since the game waited, until a known look places the try

    def __copy__(self):
        """Goes on by itself: what the copy sees later, this one doesn't know."""
        other = object.__new__(Reckoning)
        vars(other).update(vars(self))
        other.new_anchors = dict(self.new_anchors)
        other.anchors = ChainMap(other.new_anchors, self.anchors.maps[1] if isinstance(self.anchors, ChainMap) else self.anchors)
        return other

    def lose(self):
        """The game waited (a game over, a title screen): where it goes on is for a known look to say."""
        if not self._lost:
            self._lost, self._lost_at, self.sure = True, self.position, False

    reads = ()  # the bytes of memory it goes by

    @property
    def patience(self):
        """How many steps in a row that change nothing it reads it need not be told of one by one (stood)."""
        if self._settling:
            return self._settling - 1
        return GAME.settle_steps - 1 - self._still if self._still < GAME.settle_steps else math.inf

    def stood(self, steps):
        """So many steps, within its patience, changed nothing it reads."""
        self._steps += steps
        self._still += steps
        self._settling = max(self._settling - steps, 0)

    def step(self, state):
        self._steps += 1
        before, scroll = self.scroll, self.emulator.scroll(state)
        if scroll == before and self.patience == math.inf:  # most steps: it stood, and stands
            return
        settled = self._settling == 1
        if scroll != before:
            self.position, self.scroll, self._still = moved(self.position, before, scroll, BLOCK), scroll, 0
            if room_load(before, scroll):
                self._settling, self.sure = GAME.settle_steps, False
                return
        else:
            self._still += 1
        self._settling = max(self._settling - 1, 0)
        if settled or (self._still == GAME.settle_steps and not self._settling):
            self._look(state, settled)
        self.sure = not self._settling and not self._lost

    def _look(self, state, settled):
        was_lost = self._lost
        self.position, self._lost = recognise(self.anchors, self.new_anchors, self.emulator.look(state, self.scroll),
                                              self.position, self.scroll, settled, self._lost)
        # Re-placed more than a screen from where it went lost: a respawn (a game over resumes at the area's
        # entrance). A door or an item's jingle is re-placed at or next to the same spot.
        if was_lost and not self._lost and self.respawned_at is None and not within_a_screen(self._lost_at, self.position):
            self.respawned_at = self._steps - 1


class Flips(Reckoning):
    """Reckoning on a console without a scroll, whose rooms flip: when the picture changes and the player's bytes (player: their indices) leap, he walked
    out on one side and in on the other. What he lost in the leap the camera gained, so his place in the world goes on where it was."""

    def __init__(self, emulator, state, position, anchors, player):
        super().__init__(emulator, state, position, anchors)
        self._player = self.reads = player
        self._stands, self._shown = self._seen(state)

    def _seen(self, state):
        memory = self.emulator.view(state)
        return tuple(int(memory[b]) for b in self._player[:2]), self.emulator.look(state, self.scroll)

    def step(self, state):
        self._steps += 1
        before, showed = self._stands, self._shown
        self._stands, self._shown = self._seen(state)
        self._still = self._still + 1 if self._shown == showed else 0
        if not self._still:
            leaps = (now - was for now, was in zip(self._stands, before))
            self.position = tuple(p - (leap if abs(leap) > GAME.cut else 0) for p, leap in zip(self.position, leaps))
        elif self._still == GAME.settle_steps:
            self._look(state, settled=False)
        self.sure = not self._lost
