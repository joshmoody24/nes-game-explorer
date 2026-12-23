"""
How a game itself keeps the camera's position in its memory, found from play alone: no addresses, no game knowledge.

A camera's position along an axis is page * screen + fine. page: a byte that steps by a fixed amount each time the camera
has crossed a screen, less a lead of one screen where some byte says the game names the screen it scrolls towards. fine:
the byte that holds the scroll (none in a game that only flips from screen to screen). Two places can have one position
(a cave under its door, the next level): the layer bytes tell them apart, the fewest that change only when the picture is
replaced and without which one position shows two pictures.

Every claim is checked against the picture chip: how far the scroll travelled, and what the screen shows. What doesn't
add up is no answer (learned returns None), and the run goes on with dead reckoning (explorers.moved).
"""
import collections
import dataclasses
import functools
import itertools
import json
import zlib
from dataclasses import dataclass

import numpy as np

from looks import visible
from nes import SCREEN_SIZE

SIZE = np.array(SCREEN_SIZE)
TILE = 8
RAM = 2048  # the console's own memory: cartridge memory isn't searched
SPRITES = slice(0x200, 0x300)  # where most games keep the sprites to draw (nes.SPRITE_PAGE): drawn from the position, not it

COMPARE_EVERY = 10  # steps
PLAYED_NEAR = 5  # steps
SETTLE = 3  # steps the camera stands before a stay counts
FIRST_STAY = 40  # ... a try's first: it may begin in the middle of a door
EMPTY = .04  # a screen drawing on less than this share of its tiles is empty: no place to compare
ENOUGH_TURNS = 20  # crossed screens before an axis is judged
MISFIT_MOST = .15  # what a page byte leaves unexplained of crossed screens, stays and moves (right ones at most 0.09; Metroid's wrong row byte 0.23)
MERGED_CREDIBLE = .05  # a position under which more pairs than this show two pictures is wrong (right ones at most 0.02; that byte's 0.13)
MERGED_MOST = .01  # share of pairs of steps at one spot that may show two pictures (a door opened, a wall gone); layers: 3% and up
NEAR_TIE = .05
LAYER_PARTS = .2  # a layer byte tells apart at least this share of what's left,
LAYER_SCREENS = 4  # on at least this many screens,
LAYER_TRIES = 30  # in at least this many tries
AT_CUTS = .95  # share of a layer byte's changes in play that come with a new picture
NEAR = 30  # steps from it (Zelda's way down a stair is 24)
PATCHES = 1 << 20  # layers are laid out as patches of one map, this many side by side ...
PATCH = 256  # ... each this many screens wide


@dataclass(frozen=True)
class Axis:
    """One axis: its page byte and what a page adds to it (0: the camera was never seen crossing a screen), its fine byte
    and how far that is from the scroll; the byte that says when the page runs a screen ahead, and by its value how far."""
    page: int = None
    step: int = 0
    fine: int = None
    gap: int = 0
    flag: int = None
    lead: tuple = ()  # (value, screens ahead)

    def read(self, memory, size, scroll):
        """(page, fine) from memory (anything indexed by byte: one save's, or columns of many)."""
        fine = scroll % size if self.fine is None else (as_int(memory[self.fine]) - self.gap) % size
        page = as_int(memory[self.page])
        for value, screens in self.lead if self.flag is not None else ():
            page = page - self.step * screens * ((memory[self.flag] == value) & (fine > 0))
        return page, fine


def as_int(v):
    return v.astype(int) if isinstance(v, np.ndarray) else int(v)


@dataclass(frozen=True)
class Model:
    axes: tuple  # (across, down): an Axis each, or None where the camera was never seen crossing a screen
    layer: tuple = ()  # bytes

    def text(self):
        return json.dumps(dataclasses.asdict(self), sort_keys=True)

    def locate(self, memory, scroll):
        """(camera, whether it is known): the camera's position along each axis (None: only dead reckoning says), from
        memory and the hardware scroll. Not known while a game that keeps no scroll is between two screens."""
        read = [axis and axis.read(memory, size, s) for axis, size, s in zip(self.axes, SCREEN_SIZE, scroll)]
        pages = [r and r[0] for r in read]
        across, down = self.axes
        if across and down and across.page == down.page:  # one byte holds the row and the column
            wide, tall = sorted((abs(across.step), abs(down.step)))
            split = lambda page, step: page // step if abs(step) == tall else page % tall // step
            pages = [split(p, axis.step) for p, axis in zip(pages, self.axes)]
        else:
            pages = [p // axis.step if axis else None for p, axis in zip(pages, self.axes)]
        known = True
        for axis, size, s in zip(self.axes, SCREEN_SIZE, scroll):
            known = known & (axis is None or axis.fine is not None or s % size == 0)
        return tuple(p * size + r[1] if r else None for p, r, size in zip(pages, read, SCREEN_SIZE)), known

    def position(self, memory, scroll, reckoned):
        """(the camera's position in the world, whether it is known), reckoned standing in for an axis the model doesn't read."""
        camera, known = self.locate(memory, scroll)
        origin = _patch(self, tuple(int(memory[b]) for b in self.layer))
        return tuple(r if c is None else c + o for c, o, r in zip(camera, origin, reckoned)), known


@functools.lru_cache(maxsize=4096)
def _patch(model, values):
    """Where the layer the layer bytes' values name begins, along each axis the model reads: every layer has a patch of the
    map to itself, away from dead reckoning's and (the model's text is in the hash) from another model's."""
    number = 1 + zlib.crc32(bytes(values), zlib.crc32(model.text().encode())) % PATCHES
    return tuple(number * PATCH * size if axis else 0 for axis, size in zip(model.axes, SCREEN_SIZE))


def scroll_at(model, position, scroll):
    """The scroll a position goes with (nes.world_position): on an axis model reads, from the game's own byte, which can
    be a step ahead of the picture chip's."""
    return scroll if model is None else tuple(p % size if axis else s for axis, p, size, s in zip(model.axes, position, SCREEN_SIZE, scroll))


@functools.lru_cache(maxsize=4)
def read(text):
    """The model a text holds (Model.text), None for ""."""
    if not text:
        return None
    held = json.loads(text)
    axis = lambda a: a and Axis(**a | {"lead": tuple(map(tuple, a["lead"]))})
    return Model(tuple(map(axis, held["axes"])), tuple(held["layer"]))


# Play to learn from: the run's own tries


class Recorder:
    """A try's steps as they are played, for a Play."""

    def __init__(self):
        self.memory, self.scroll, self.nametable = [], [], []

    def step(self, memory, scroll, nametable):
        self.memory.append(memory[:RAM])
        self.scroll.append(scroll)
        self.nametable.append(nametable)

    def packed(self):
        """(steps, blob): each row as its difference from the one before, about 140 bytes a step."""
        rows = np.concatenate([np.array(self.memory, np.uint8), np.frombuffer(b"".join(self.nametable), np.uint8).reshape(len(self.nametable), -1),
                               np.array(self.scroll, "<i4").view(np.uint8).reshape(len(self.scroll), -1)], 1)
        rows[1:] ^= rows[:-1].copy()
        return len(rows), zlib.compress(rows.T.tobytes(), 1)


class Recordings:
    """An even draw of most tries out of all a chunk plays (a reservoir), as Recorders packed them."""

    def __init__(self, most, rng):
        self.most, self.rng, self.asked, self.kept = most, rng, 0, []

    def wants_next(self):
        """Whether to record the next try."""
        self.asked += 1
        return bool(self.rng.random() < self.most / self.asked)

    def add(self, recording):
        if len(self.kept) < self.most:
            self.kept.append(recording)
        else:
            self.kept[self.rng.integers(self.most)] = recording

    def steps(self):
        return sum(steps for steps, _ in self.kept)

    def play(self, most_steps, player):
        """The first most_steps of them as a Play (player: see Play)."""
        total, at = min(self.steps(), most_steps), 0
        memory, scroll = np.zeros((total, RAM), np.uint8), np.zeros((total, 2), int)
        tiles, tries = np.zeros((total, 30, 32), np.uint8), np.zeros(total, int)
        for number, (steps, blob) in enumerate(self.kept):
            rows = np.bitwise_xor.accumulate(np.frombuffer(zlib.decompress(blob), np.uint8).reshape(-1, steps).T[:total - at], 0)
            these = slice(at, at + len(rows))
            memory[these], scroll[these], tries[these] = rows[:, :RAM], rows[:, -8:].copy().view("<i4"), number
            tiles[these] = [visible(nametable, seen) for nametable, seen in zip(rows[:, RAM:-8], scroll[these].tolist())]
            at += len(rows)
            if at == total:
                break
        return Play(memory, scroll, tiles, tries, [b for b in player if b < RAM])


def wrap(d, size=256):
    """d the short way round."""
    return (d + size // 2) % size - size // 2


class Play:
    """Steps of play, a row each: memory, the hardware scroll, the tiles on screen and the try. player: the bytes the player's
    own position is in (Settings.player_bytes), if known."""

    def __init__(self, memory, scroll, tiles, tries, player=()):
        self.memory, self.tiles, self.tries = memory, tiles, tries
        self.scroll = scroll % SIZE
        self.steps = n = len(tries)
        self.begins = np.r_[True, tries[1:] != tries[:-1]]
        # In play: the player moves shortly before and after. Not in a menu, nor dying (Zelda's song stops then, the byte that tells its caves apart).
        moved, player = np.zeros(n, bool), list(player) or slice(None)
        for some in np.array_split(np.arange(1, n), n // 20000 + 1):
            moved[some] = (memory[some][:, player] != memory[some - 1][:, player]).any(1)
        so_far = np.r_[0, np.cumsum(moved & ~self.begins)]
        steps = np.arange(n)
        before = so_far[steps + 1] > so_far[np.maximum(steps - PLAYED_NEAR, 0)]
        after = so_far[np.minimum(steps + PLAYED_NEAR + 1, n)] > so_far[steps + 1]
        self.in_play = before & after
        self.compared = (steps % COMPARE_EVERY == 0) & self.in_play  # pictures are
        moves = np.zeros((n, 2), int)
        moves[1:] = wrap(self.scroll[1:] - self.scroll[:-1], SIZE)
        moves[self.begins] = 0
        self.travelled = np.cumsum(moves, 0)  # the camera's, each move the short way round
        self.ground = np.array([np.bincount(t).argmax() for t in tiles.reshape(n, -1)], np.uint8)  # each picture's commonest tile
        self.empty = (tiles != self.ground[:, None, None]).mean((1, 2)) < EMPTY
        # One step stands for each stay of the camera: its middle. A game names the next screen some steps before it scrolls.
        start = np.flatnonzero(self.begins | moves.any(1))
        length = np.diff(np.r_[start, n])
        self.stays = (start + length // 2)[length > np.where(self.begins[start], FIRST_STAY, SETTLE)]
        self.stays = self.stays[~self.empty[self.stays]]
        a, b = self.stays[:-1], self.stays[1:]
        empties = np.cumsum(self.empty)
        walked = (tries[a] == tries[b]) & (empties[a] == empties[b])
        self.moves = a[walked], b[walked]  # from each stay to its try's next, with no empty screen between (a death, a new level)

    def pages_crossed(self, axis, a, b):
        return (self.scroll[a, axis] + self.travelled[b, axis] - self.travelled[a, axis]) // SIZE[axis]

    def replaced(self, a, b, dx=0, dy=0):
        """Whether steps b show another picture than steps a, the camera having moved (dx, dy) tiles: over half of what
        either draws on its commonest tile differs (an empty sky or cave is alike everywhere)."""
        seen_a, seen_b = shared_ground(self.tiles[a], self.tiles[b], dx, dy)
        drawn = (seen_a != self.ground[a, None, None]) | (seen_b != self.ground[b, None, None])
        return (seen_a != seen_b).sum((1, 2)) > .5 * np.maximum(drawn.sum((1, 2)), 60)


def shared_ground(a, b, dx, dy):
    """What two pictures (or stacks of them) both show, the camera (dx, dy) tiles further on in b."""
    cut = lambda t, x, y: t[..., max(0, y):30 + min(0, y), max(0, x):32 + min(0, x)]
    return cut(a, dx, dy), cut(b, -dx, -dy)


# Finding the bytes


def better(play, old, rng, log=lambda line: None):
    """The model to go by after play: a new one if there was none, if it reads an axis old doesn't, if it merges under half of
    the ground old does (a layer play had not reached when old was found) and splits no more, or if it splits less and merges
    no more (old took a counter for a layer: play has died since)."""
    new, _ = learned(play, rng, log)
    if old is None or new is None or new == old:
        return new or old
    (old_merged, old_split, _), (merged, split, _) = (faults_of(play, model, rng) for model in (old, new))
    log(f"merged {old_merged:.1%} by the old one, {merged:.1%} by the new; split {old_split:.1%}, {split:.1%}")
    reads = lambda model: sum(axis is not None for axis in model.axes)
    tidier = old_merged > MERGED_MOST and merged < old_merged / 2 and split <= old_split + .02
    whole = split < old_split - .02 and merged <= old_merged + MERGED_MOST
    return new if reads(new) > reads(old) or tidier or whole else old


@dataclass(frozen=True)
class Found:
    """An axis and the shares of crossed screens (turns), stays, and moves (smooth) its page and fine bytes account for."""
    axis: Axis
    turns: float
    stays: float
    smooth: float

    def misfit(self):
        return 3 - self.turns - self.stays - self.smooth


def learned(play, rng, log=lambda line: None):
    """(the game's Model or None, everything that disagrees with it) from play."""
    fine = [fine_byte(play, axis) for axis in (0, 1)]
    found = [page_bytes(play, axis, fine[axis]) for axis in (0, 1)]
    if None in found:
        log(f"no byte follows the camera {' or '.join(name for name, f in zip(('across', 'up and down'), found) if f is None)}")
        return None, np.inf
    models = [fitted(play, pair, rng) for pair in itertools.product(*(f or [None] for f in found))]
    disagreement, merged, model = min(models, key=lambda m: m[0])
    credible = merged < MERGED_CREDIBLE and any(model.axes)
    log(f"{'position bytes' if credible else 'nothing adds up; the best'}: {model.text()} (disagreement {disagreement:.3f}, merged {merged:.1%})")
    return model if credible else None, disagreement


def fine_byte(play, axis):
    """(the byte that holds the scroll along axis, its gap to it), or (None, 0) where the camera always rests at 0."""
    off = play.stays[play.scroll[play.stays, axis] != 0]
    if len(off) < .02 * len(play.stays) or len(np.unique(play.scroll[off, axis])) < 8:
        return None, 0
    off = off[np.linspace(0, len(off) - 1, min(len(off), 1500)).astype(int)]
    gaps = (play.memory[off].astype(int) - play.scroll[off, axis][:, None]) % SIZE[axis]
    def share(b):
        counts = np.bincount(gaps[:, b], minlength=256)
        return (counts + np.roll(counts, 1) + np.roll(counts, -1)).max(), b, int(counts.argmax())
    best = max((share(b) for b in range(RAM) if len(np.unique(play.memory[off, b])) > 8), key=lambda s: (s[0], -s[1]), default=(0, None, 0))
    return best[1:] if best[0] > .9 * len(off) else (None, 0)


def page_bytes(play, axis, fine, tried=12):
    """The bytes that could be the page along axis (Found, best first, near ties only); [] where the camera hardly ever
    crossed a screen; None if it did and no byte accounts for it."""
    a, b = play.moves
    crossed = play.pages_crossed(axis, a, b)
    # A screen that shows what the last one did leads back to itself, or is its twin: no evidence either way.
    again = (crossed != 0) & ((play.tiles[a] != play.tiles[b]).mean((1, 2)) < .02)
    use = (play.pages_crossed(1 - axis, a, b) == 0) & ~again
    a, b, crossed = a[use], b[use], crossed[use]
    turned = crossed != 0
    if turned.sum() < ENOUGH_TURNS:
        return []
    changes = wrap(play.memory[b].astype(np.int16) - play.memory[a])
    steps = np.array([_step(changes[turned, c], crossed[turned]) for c in range(RAM)])
    turns = (changes[turned] == steps * crossed[turned, None]).mean(0) * (steps != 0)
    turns[SPRITES] = 0
    stays = (changes[~turned] == 0).mean(0) if (~turned).any() else np.ones(RAM)
    candidates = np.argsort(-(turns + .5 * stays), kind="stable")[:tried].tolist()
    found = [_judged(play, axis, Axis(c, int(steps[c]), *fine), a, b, crossed, changes[:, c]) for c in candidates if steps[c]]
    best = min(f.misfit() for f in found)
    return sorted((f for f in found if f.misfit() <= min(MISFIT_MOST, best + .05)), key=Found.misfit)[:3] or None


def _step(changes, crossed):
    """What a byte most often changes by when one screen is crossed (0: it doesn't)."""
    one = (changes * np.sign(crossed))[(abs(crossed) == 1) & (changes != 0)]
    return np.bincount(one + 128).argmax() - 128 if len(one) else 0


def _judged(play, axis, plain, a, b, crossed, changes):
    """plain (an Axis) as it accounts for the moves from stays a to b, with a flag for its lead if one explains, in the
    half of the tries it wasn't fitted on, half of what plain doesn't."""
    off = changes - plain.step * crossed
    fitting = play.tries[a] % 2 == 0
    flag, lead = _lead(play, axis, plain.step, off[fitting], a[fitting], b[fitting])
    good = off == 0
    if flag is not None:
        ahead = lead[play.memory[b, flag]] * (play.scroll[b, axis] > 0) - lead[play.memory[a, flag]] * (play.scroll[a, axis] > 0)
        led = off == plain.step * ahead
        if (~led[~fitting]).mean() < .5 * (~good[~fitting]).mean():
            good, plain = led, dataclasses.replace(plain, flag=flag, lead=tuple((int(v), int(lead[v])) for v in np.flatnonzero(lead)))
    page, fine = plain.read(play.memory.T, SIZE[axis], play.scroll[:, axis])
    whole = page // plain.step * SIZE[axis] + fine
    moves = np.diff(play.travelled[:, axis])
    small = ~play.begins[1:] & (moves != 0) & (abs(moves) <= 16) & (plain.fine is not None)  # with no fine byte it is known only at rest
    turned = crossed != 0
    share = lambda which, of: float(which[of].mean()) if of.any() else 1.
    return Found(plain, share(good, turned), share(good, ~turned), share(abs(np.diff(whole)) < 128, small))


def _lead(play, axis, step, off, a, b):
    """(the byte whose value best says when a page byte runs a screen ahead of the camera, [256] by how many screens), or (None, None)."""
    if (off != 0).mean() < .03:
        return None, None
    from_, to, lit_a, lit_b = play.memory[a], play.memory[b], play.scroll[a, axis] > 0, play.scroll[b, axis] > 0
    best, seen = (0, None, None), set()
    for byte in range(RAM):
        values = np.unique(np.r_[from_[:, byte], to[:, byte]])
        column = from_[:, byte].tobytes() + to[:, byte].tobytes()
        if not 2 <= len(values) <= 8 or column in seen:
            continue
        seen.add(column)
        explained = lambda lead: (off == step * (lead[to[:, byte]] * lit_b - lead[from_[:, byte]] * lit_a)).mean()
        for start in (0, 1, -1):
            lead = np.zeros(256, int)
            lead[values] = start
            for v in np.r_[values, values]:
                lead = max((np.where(np.arange(256) == v, ahead, lead) for ahead in (lead[v], 0, 1, -1)), key=explained)
            if explained(lead) > best[0]:
                best = explained(lead), byte, lead
    return best[1:]


def fitted(play, found, rng):
    """(everything that disagrees, the share merged, the Model) of an axis pair (Found or None each) with its layer bytes."""
    merged, twice, model = faults_of(play, Model(tuple(f and f.axis for f in found), None), rng)
    return merged + twice + sum(f.misfit() for f in found if f), merged, model


def faults_of(play, model, rng):
    """(share of pairs at one spot that show two pictures, share of equal pictures at two spots, model) over play; a model
    whose layer is None gets its layer bytes here."""
    camera, known = located(model, play)
    at = np.flatnonzero(play.compared & known & ~play.empty)
    a, b, differ = pairs_at_one_spot(play, at, camera, rng)
    if model.layer is None:
        model = dataclasses.replace(model, layer=layers(play, a, b, (camera[a] // SIZE) @ (1, 1 << 20), differ, only_at_cuts(play, cuts(play, known))))
    layer = play.memory[:, list(model.layer)]
    together = (layer[a] == layer[b]).all(1)
    return float(((differ > .25) & together).sum() / max(len(a), 1)), twice(play, at, camera, layer, rng), model


def located(model, play):
    """(camera [steps, 2], known [steps]) of a model without layers over play; the scroll along an axis it doesn't read."""
    camera, known = model.locate(play.memory.T, play.scroll.T)
    return np.stack([play.scroll[:, axis] if c is None else c for axis, c in enumerate(camera)], 1), np.broadcast_to(known, play.steps)


def _drawn_pairs(play, groups, rng, most=20000):
    """About most pairs of steps of different tries, drawn evenly from groups of steps."""
    groups = [np.array(g) for g in groups if len(g) > 1]
    each = most // max(len(groups), 1) + 1
    if not groups:
        return np.zeros(0, int), np.zeros(0, int)
    a, b = map(np.concatenate, zip(*((rng.choice(g, each), rng.choice(g, each)) for g in groups)))
    apart = play.tries[a] != play.tries[b]
    return a[apart], b[apart]


def pairs_at_one_spot(play, at, camera, rng):
    """(steps a, steps b, the share of the ground both show that differs) for pairs of steps of at that camera says look
    at the same ground, from different tries."""
    spots = collections.defaultdict(list)
    for step, page in zip(at.tolist(), map(tuple, (camera[at] // SIZE).tolist())):
        spots[page].append(step)
    a, b = _drawn_pairs(play, spots.values(), rng)
    near = (abs(camera[a] - camera[b]) <= SIZE // 3).all(1)
    a, b = a[near], b[near]
    shifts = wrap(play.scroll[b] // TILE - play.scroll[a] // TILE, SIZE // TILE)
    return a, b, np.array([np.not_equal(*shared_ground(play.tiles[i], play.tiles[j], *shift)).mean() for i, j, shift in zip(a, b, shifts.tolist())])


def twice(play, at, camera, layer, rng):
    """The share of equal pictures camera and layer (a row a step) file at two spots: a game's real twins, and every split a
    wrong byte makes."""
    pictures = collections.defaultdict(list)
    for step in at.tolist():
        pictures[play.tiles[step].tobytes()].append(step)
    a, b = _drawn_pairs(play, pictures.values(), rng)
    apart = (abs(camera[a] - camera[b]) > 16).any(1) | (layer[a] != layer[b]).any(1)
    return float(apart.mean()) if len(a) else 0.


def cuts(play, known, over=8):
    """[steps]: whether the picture is replaced there by no camera move, at once or over a few steps (a curtain): a cave, a
    pipe, a new level, a death."""
    cut = np.zeros(play.steps, bool)
    moves = np.zeros((play.steps, 2), int)
    moves[1:] = wrap(play.scroll[1:] // TILE - play.scroll[:-1] // TILE, SIZE // TILE)
    going = ~play.begins & known & np.r_[False, known[:-1]]
    leaps = (abs(moves) > 4).any(1)
    cut |= going & leaps
    def mark(steps, back, *shift):
        for some in np.array_split(steps, len(steps) // 20000 + 1):
            cut[some] |= play.replaced(some - back, some, *shift)
    for shift in np.unique(moves[going & ~leaps], axis=0).tolist():
        mark(np.flatnonzero(going & ~leaps & (moves == shift).all(1)), 1, *shift)
    stood = (play.tries[over:] == play.tries[:-over]) & (play.travelled[over:] == play.travelled[:-over]).all(1) & known[over:] & known[:-over]
    mark(np.flatnonzero(stood) + over, over)
    return cut


def only_at_cuts(play, cut):
    """[bytes]: whether a byte changes in play only within some steps of a cut (one that never changes: no evidence against it)."""
    so_far = np.r_[0, np.cumsum(cut)]
    steps = np.arange(play.steps)
    near = so_far[np.minimum(steps + NEAR, play.steps)] > so_far[np.maximum(steps - NEAR, 0)]
    def elsewhere(byte):
        changed = np.flatnonzero((play.memory[1:, byte] != play.memory[:-1, byte]) & ~play.begins[1:] & play.in_play[1:]) + 1
        return (~near[changed]).sum() / max(len(changed), 50)
    return np.array([elsewhere(byte) <= 1 - AT_CUTS for byte in range(RAM)])


def layers(play, a, b, screen, differ, eligible):
    """The fewest bytes that tell apart steps a and b (screen: a number for the screen each pair is on) where one spot shows two pictures, and hardly any
    where it shows the same."""
    another, same = differ > .25, differ < .05
    apart = play.memory[a] != play.memory[b]
    apart[:, ~eligible] = False
    apart[:, SPRITES] = False
    # Near ties go to the byte most others change with: a game writes down where it is in many bytes at once (its level's
    # number, address, palette), and a stray one goes its own way.
    company = np.zeros(RAM, int)
    alike = collections.defaultdict(list)
    for byte in np.flatnonzero(eligible).tolist():
        _, first, value = np.unique(play.memory[::COMPARE_EVERY, byte], return_index=True, return_inverse=True)
        alike[np.argsort(np.argsort(first))[value].astype(np.uint8).tobytes()].append(byte)
    for bytes_ in alike.values():
        company[bytes_] = len(bytes_)
    chosen = []
    while another.sum() > MERGED_MOST * len(a):
        parts, splits = apart[another].mean(0), apart[same].mean(0) if same.any() else np.zeros(RAM)
        # A layer is another map over the same ground: many tries see it, on many screens. One odd screen is a title or a changed room.
        seen_on = lambda of: np.sum([apart[another][of[another] == k].any(0) for k in np.unique(of[another])], 0)
        fits = (parts >= np.maximum(LAYER_PARTS, 5 * splits)) & (seen_on(screen) >= LAYER_SCREENS) & (seen_on(play.tries[a]) >= LAYER_TRIES)
        if not fits.any():
            break
        gain = np.where(fits, parts - splits, -1)
        byte = int(np.where(gain >= gain.max() - NEAR_TIE, company, -1).argmax())
        chosen.append(byte)
        another, same = another & ~apart[:, byte], same & ~apart[:, byte]
    return tuple(chosen)
