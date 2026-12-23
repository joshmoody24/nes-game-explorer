"""
Pretend games: tiny worlds with known answers, played by the real keep rule and the real choice, so a fault in either
shows in seconds instead of hours. A world is a text map and a line per letter (pretend_worlds.py). Not covered: what the
run learns (each world states its own hoard list), looks other than the empty screen, and inherited button habits.
"""
import hashlib
from collections import deque
from dataclasses import dataclass, replace
from functools import cached_property
from typing import NamedTuple

import numpy as np

import keep
from hoard import PROVEN, marked
from archive import Archive
from choice import Choice
from explorers import keep_unless_beaten
from routes import ROOT
from states import Store

LEFT, RIGHT, UP, DOWN, FIRE = BUTTONS = range(5)
MOVES = {LEFT: (-1, 0), RIGHT: (1, 0), UP: (0, -1), DOWN: (0, 1)}
STEPS_PER_TRY = 50  # explorers.Settings.steps_per_segment
HOLD = 0.8  # chance to press the same button again; Metroid's 0.9-0.99 crosses a whole pretend map in one hold
ROOM = 8, 4  # cells
GAME_OVER = 5  # steps a game over stays on screen, where a world has one (World.appears)
EMPTY_SCREEN = 0  # the look all waiting saves share; in play every save counts as the only one with its look


class Prize(NamedTuple):
    """Picked up by walking onto it."""
    item: str = None
    capacity: int = 0  # room for this many more shots, and those shots


class Door(NamedTuple):
    """Opens to who walks into it holding all of items and room for capacity shots; it takes shots of their shots."""
    items: tuple = ()
    shots: int = 0
    capacity: int = 0


class Fight(NamedTuple):
    """Won by pressing FIRE hits times in a row beside it; every step there costs hurts energy. hurts 0: a hard way through."""
    hits: int
    hurts: int = 0
    prize: Prize = Prize()
    shuts: bool = False  # winning only puts you on its far side, and it's shut again behind you


class Gain(NamedTuple):
    """Ground that changes what you carry at every step onto it."""
    energy: int = 0
    shots: int = 0


ALWAYS = {"+": Gain(energy=5), "*": Gain(shots=1), "^": Gain(energy=-5)}


class State(NamedTuple):
    at: tuple  # (column, row)
    energy: int
    shots: int
    capacity: int
    items: frozenset = frozenset()
    gone: frozenset = frozenset()  # cells of prizes taken, doors opened and fights won
    hits: int = 0  # FIREs in a row at the fight beside you: no place or holding shows it
    junk: bytes = b""
    waiting: int = 0  # steps until the buttons work again after a death: a game over, then the player appears


@dataclass(frozen=True)
class World:
    map: str
    things: dict
    energy: int = 30  # at the start, and after a death, which restarts at S
    most_energy: int = 99
    capacity: int = 10
    junk: int = 0  # listed bytes that mean nothing and change at every step
    unlisted: tuple = ()  # items the hoard list doesn't have
    appears: int = 0  # steps the player takes to appear after a game over, both on an empty screen; 0: a death restarts at once
    restarts_at_r: str = None  # who holds this item restarts at R, not S
    line: tuple = ()  # a line of saves that is there from the first, at 1, 2, ...: (energy, letters it has picked up, opened or won)

    @cached_property
    def cells(self):
        rows = self.map.split()
        assert len({len(row) for row in rows}) == 1, f"a map's rows must be equally wide: {[len(row) for row in rows]}"
        return {(x, y): letter for y, row in enumerate(rows) for x, letter in enumerate(row)}

    def find(self, letter):
        return next(cell for cell, c in self.cells.items() if c == letter)

    def start(self):
        return State(self.find("S"), self.energy, self.capacity, self.capacity, junk=bytes(self.junk))

    def first_saves(self):
        """What the archive starts with: the start, then the line, each save the parent of the next."""
        return [self.start()] + [self.start()._replace(
            at=self.find(str(number)), energy=energy, gone=frozenset(map(self.find, letters)),
            items=frozenset(self.things[letter].item for letter in letters if isinstance(self.things[letter], Prize)))
            for number, (energy, letters) in enumerate(self.line, 1)]

    def thing(self, state, cell):
        return None if cell in state.gone else (ALWAYS | self.things).get(self.cells[cell])

    @cached_property
    def listed_items(self):
        prizes = [getattr(thing, "prize", thing) for thing in self.things.values()]
        return sorted({p.item for p in prizes if isinstance(p, Prize) and p.item} - set(self.unlisted))

    def hoard_list(self):
        return ",".join(["energy", "shots", "capacity&255"] + [f"{item}&1" for item in self.listed_items]
                        + [f"junk{k}" for k in range(self.junk)])

    def holdings(self, state):
        return (state.energy, state.shots, state.capacity, *(int(item in state.items) for item in self.listed_items), *state.junk)


def place(world, state):
    (x, y), (wide, high) = state.at, ROOM
    return "scroll" if state.waiting <= world.appears else "game over", x // wide, y // high, x, y


def look(state):
    return EMPTY_SCREEN if state.waiting else None


def step(world, state, button):
    """The state after pressing button: always the same for the same state and button."""
    after = wait(world, state) if state.waiting else fight(world, fire(world, state) if button == FIRE else move(world, state, button), button)
    if after.energy <= 0 and not after.waiting:
        after = after._replace(waiting=world.appears + GAME_OVER) if world.appears else restarted(world, after)
    return after._replace(junk=hashlib.blake2b(state.junk + bytes([button]), digest_size=world.junk).digest() if world.junk else b"")


def wait(world, state):
    after = state._replace(waiting=state.waiting - 1)
    return restarted(world, after) if after.waiting == world.appears else after


def restarted(world, state):
    return state._replace(at=world.find("R" if world.restarts_at_r in state.items else "S"), energy=world.energy, hits=0)


def move(world, state, button):
    cell = state.at[0] + MOVES[button][0], state.at[1] + MOVES[button][1]
    thing, walked = world.thing(state, cell), state._replace(at=cell)
    if world.cells[cell] == "#" or isinstance(thing, Fight):
        return state
    if isinstance(thing, Door):
        opens = state.items.issuperset(thing.items) and state.shots >= thing.shots and state.capacity >= thing.capacity
        return walked._replace(shots=state.shots - thing.shots, gone=state.gone | {cell}) if opens else state
    if isinstance(thing, Prize):
        return taken(walked, thing, cell)
    if isinstance(thing, Gain):
        return walked._replace(energy=min(state.energy + thing.energy, world.most_energy), shots=min(state.shots + thing.shots, state.capacity))
    return walked


def fight_beside(world, state):
    """The cell of the fight next to the player, or None."""
    beside = ((state.at[0] + dx, state.at[1] + dy) for dx, dy in MOVES.values())
    return next((cell for cell in beside if isinstance(world.thing(state, cell), Fight)), None)


def fire(world, state):
    return state if fight_beside(world, state) else state._replace(shots=max(state.shots - 1, 0))


def fight(world, state, button):
    cell = fight_beside(world, state)
    if cell is None:
        return state._replace(hits=0)
    foe = world.thing(state, cell)
    hit = state._replace(energy=state.energy - foe.hurts, hits=state.hits + 1 if button == FIRE else 0)
    if hit.hits < foe.hits or hit.energy <= 0:
        return hit
    if foe.shuts:
        return hit._replace(at=(2 * cell[0] - state.at[0], 2 * cell[1] - state.at[1]), hits=0)
    return taken(hit, foe.prize, cell)._replace(hits=0)


def taken(state, prize, cell):
    return state._replace(items=state.items | {prize.item} if prize.item else state.items, capacity=state.capacity + prize.capacity,
                          shots=state.shots + prize.capacity, gone=state.gone | {cell})


def random_try(world, state, rng):
    """(button, state after it) for each step of a try."""
    drawn, held = rng.integers(len(BUTTONS), size=STEPS_PER_TRY).tolist(), (rng.random(STEPS_PER_TRY) < HOLD).tolist()
    button = drawn[0]
    for fresh, holds in zip(drawn, held):
        button = button if holds else fresh
        state = step(world, state, button)
        yield button, state


class Score(NamedTuple):
    tries: int  # until a save standing on the goal was kept; most_tries + 1: never
    made: int  # tries that won a fight for a prize their start hadn't
    kept: int  # ... and left a save that had


def play(world, seed, most_tries, keep_rule=keep.RULE, item_age=False, proven_health=False, errands=False, archive=None):
    """The explorer's loop, main process and worker in one: the real choice picks, the real keep rules judge. proven_health: energy
    and shots are marked as proven supplies, as errands and keep.UNMATCHED need."""
    hoard_list = marked(world.hoard_list(), {"energy", "shots"}, PROVEN) if proven_health or errands or keep_rule == keep.UNMATCHED else world.hoard_list()
    rng = np.random.default_rng(seed)
    archive = archive or Archive(states=Store(None), keep_rule=keep_rule, hoard_list=hoard_list)
    choice, known = Choice(archive, item_age=item_age, errands=errands), {}
    foes = {cell for cell, c in world.cells.items() if getattr(world.things.get(c), "prize", Prize()) != Prize()}
    won = lambda state: state.gone & foes

    def offer(state, parent, path):
        # stored: the archive only passes a state's key on, and here the state is its own
        if archive.offer(place(world, state), None, world.holdings(state), parent, path, stored=state, look=look(state)):
            visit = archive.visit(len(archive.places) - 1)
            known[place(world, state)] = keep.kept(known.get(place(world, state), []), visit)
            return True
        return False

    for parent, state in enumerate(world.first_saves(), -1):
        offer(state, parent, archive.routes.add(ROOT, b""))
    made = kept = 0
    for tries in range(1, most_tries + 1):
        index = choice.pick(rng)
        start, route = archive.states.keys[index], archive.paths[index]
        found, pressed, end = {}, bytearray(), start
        for button, end in random_try(world, start, rng):
            pressed.append(button)
            keep_unless_beaten(found, known, place(world, end), 0, (end, archive.length(route) + len(pressed), world.holdings(end), None))
        saved = [state for finds in found.values() for state, length, *_ in finds
                 if offer(state, index, archive.routes.add(route, pressed[:length - archive.length(route)]))]
        made += won(end) > won(start)
        kept += any(won(state) > won(start) for state in saved)
        if any(world.cells[state.at] == "G" for state in saved):
            return Score(tries, made, kept)
    return Score(most_tries + 1, made, kept)


def steps_to_goal(world):
    """{state: the fewest steps from it to the goal}, over every state the start can lead to (junk left out); the ones
    missing can't get there."""
    start = world.start()._replace(junk=b"")
    before, queue = {start: []}, deque([start])
    plain = replace(world, junk=0)
    while queue:
        state = queue.popleft()
        for button in BUTTONS:
            after = step(plain, state, button)
            if after not in before:
                before[after] = []
                queue.append(after)
            before[after].append(state)
    left = {state: 0 for state in before if world.cells[state.at] == "G"}
    queue = deque(left)
    while queue:
        state = queue.popleft()
        for earlier in before[state]:
            if earlier not in left:
                left[earlier] = left[state] + 1
                queue.append(earlier)
    assert start in left, "this world can't be won"
    return left


def play_knowing(world, seed, most_tries, left):
    """The ceiling: the same random buttons, every try from the state seen that is truly nearest the goal (left: steps_to_goal)."""
    rng, best = np.random.default_rng(seed), world.start()._replace(junk=b"")
    far = len(left)
    for tries in range(1, most_tries + 1):
        seen = [state._replace(junk=b"") for _, state in random_try(world, best, rng)]
        best = min([best] + seen, key=lambda state: left.get(state, far))
        if left[best] == 0:
            return tries
    return most_tries + 1


def play_blind(world, seed, most_tries):
    """The floor: random buttons, every try from the start."""
    rng = np.random.default_rng(seed)
    return next((tries for tries in range(1, most_tries + 1)
                 if any(world.cells[state.at] == "G" for _, state in random_try(world, world.start(), rng))), most_tries + 1)
