"""
Does our QuickNES (shim/*.patch), with the ROM's translated code where that was made here (translated/), play exactly as the stock one? Twins plays every call on both, side by
side, and compares the whole save state, the RAM and any picture asked for. Tries are the explorer's own
(explorers.explore: its buttons, probes and START presses) from saves drawn at random from the facts; then play from
power-on (title and menus), and play that never loads a state. Raises Differ at the first byte that isn't the same.
Not for cartridges with their own sound chip (VRC6, VRC7, Namco 163, FME-7): its wave positions stop with the sound off, so the states differ.

Usage: python -m checks.core_check <facts file> [<facts file> ...] [--frames 10000000] [--unbroken 1000000] [--workers 10]
(the game is EXPLORER_GAME's; --unbroken frames are played by each worker, --frames by all of them together)
"""
import argparse
import os
import shutil
import tempfile
import zlib
from collections import Counter

import numpy as np

import facts
import game
import states
import workers
from controls import FRAMES_PER_STEP, actions
from dice import Dice
from emulator import Emulator
from explorers import Settings, explore, place_of_state
from listening import Experience
from reckoning import room_load
from shared_places import Known

GAME = game.current()
UNSET = 49, 52  # bytes of the state's PPUR block the stock core never sets: whatever memory held
POWER_ON_SHARE = 0.05


class Differ(Exception):
    pass


class Twins(Emulator):
    """The patched core, with the stock core played beside it and held to it."""
    stock = None  # until the patched one is set up

    def __init__(self, rom, pieces=None):
        super().__init__(os.environ["QUICKNES_CORE"], rom, pieces=pieces)
        with tempfile.NamedTemporaryFile(suffix=".so") as shim:  # a shim of its own: one holds one core's buttons
            shutil.copy(os.environ["SHIM"], shim.name)
            self.stock = Emulator(os.environ["STOCK_QUICKNES_CORE"], rom, shim_path=shim.name)
        self.frames, self.seen, self._saves, self._last_scroll = 0, Counter(), 0, None
        self.compared()  # as switched on: a game's start loads that state (nes.start_game)

    def run(self, buttons=0, frames=1, picture=False):
        super().run(buttons, frames, picture)
        self.stock.run(buttons, frames, picture)
        self.frames += frames
        state = self.compared()
        if picture and not np.array_equal(self.picture(), self.stock.picture()):
            raise Differ(f"the picture after {self.frames} frames")
        self._note(state)

    def compared(self):
        """The state both cores are in."""
        mine, theirs = super().save(), self.stock.save()
        unset = [self.layout._blocks["PPUR"][0] + k for k in UNSET]
        if mine[:unset[0]] != theirs[:unset[0]] or mine[unset[1]:] != theirs[unset[1]:]:
            at = next(k for k, (a, b) in enumerate(zip(mine, theirs)) if a != b and not unset[0] <= k < unset[1])
            block = next((name for name, (start, size) in self.layout._blocks.items() if start <= at < start + size), "header")
            raise Differ(f"byte {at} of the state ({block}) after {self.frames} frames: {mine[at]}, stock {theirs[at]}")
        if not np.array_equal(self.ram, self.stock.ram):
            raise Differ(f"RAM after {self.frames} frames")
        return mine

    def save(self):
        """Either core's state, in turn: each loads in both."""
        if self.stock is None:
            return super().save()
        self._saves += 1
        state = self.compared()
        return state if self._saves % 2 else self.stock.save()

    def load(self, state):
        super().load(state)
        self.stock.load(state)
        self._last_scroll = None

    def exchange(self):
        """Each core carries on from the state the other saved."""
        mine, theirs = super().save(), self.stock.save()
        super().load(theirs)
        self.stock.load(mine)

    def _note(self, state):
        """What the play went through (seen), to tell what the comparison covered. The rooms and modes are the profile's
        labels, all 0 for a game read for nothing (nes.no_labels); its backgrounds tell instead."""
        view, scroll = self.view(state), self.scroll(state)
        area, *room, _, mode = GAME.labels(view)
        self.seen[f"mode {mode}"] += 1
        self.seen["room", area, *room] += 1
        self.seen["room loads"] += self._last_scroll is not None and room_load(self._last_scroll, scroll)
        self._last_scroll = scroll
        if self.seen["steps"] % 16 == 0:
            self.seen["background", zlib.crc32(self.nametable(state))] += 1
        self.seen["steps"] += 1


def random_play(twins, rng, frames, start_share, exchanges=False):
    """Held buttons, a picture asked for now and then, and START now and then: mostly twice, or half the play is a pause."""
    *buttons, start = actions(True)
    pressed, until = 0, twins.frames + frames
    while twins.frames < until:
        if rng.random() < 0.05:
            pressed = buttons[rng.integers(len(buttons))]
            if rng.random() < start_share:
                for button in (start, 0, start) if rng.random() < 0.9 else (start,):
                    twins.run(button, 2 * FRAMES_PER_STEP)
        twins.run(pressed, FRAMES_PER_STEP, picture=rng.random() < 0.002)
        if exchanges and rng.random() < 0.01:
            twins.exchange()


def saves(paths, rng, count):
    """(state, button odds) of count saves drawn from the facts files."""
    drawn = []
    for path in paths:
        connection = facts.reader(path)
        states.use(connection)
        keys = connection.execute("SELECT run, row FROM states").fetchall()
        chosen = [keys[k] for k in rng.integers(len(keys), size=-(-count // len(paths)))]
        styles = {run: facts.rows_at(connection, run, "saves", ("style",), [row for r, row in chosen if r == run]) for run in {run for run, _ in chosen}}
        for run, row in chosen:
            packed, = connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, row)).fetchone()
            drawn.append((states.unpack(packed), *styles[run].get(row, (None,))))  # compact starts keep saves' states without their rows: even odds
    return [drawn[k] for k in rng.permutation(len(drawn))]


def compare(paths, frames, unbroken, seed):
    """One worker's share: what its play went through (Twins.seen)."""
    twins, rng, dice, settings, experience = Twins(GAME.rom), np.random.default_rng(seed), Dice(seed), Settings(), Experience()
    power_on = twins.save()
    random_play(twins, rng, int(frames * POWER_ON_SHARE), start_share=0.3)
    twins.load(power_on)
    GAME.start_game(twins)
    if unbroken:
        random_play(twins, rng, unbroken, start_share=0.05)
    tries, until = 0, twins.frames + int(frames * (1 - POWER_ON_SHARE))
    while twins.frames < until:
        for state, style in saves(paths, rng, 100):
            twins.load(state)
            segment = explore(twins, dice, settings, Known(), experience, 0, state, 0, place_of_state(twins, state, settings), twins.scroll(state), style)
            random_play(twins, rng, 100, start_share=0.05, exchanges=True)
            tries += 1
            twins.seen["tries that died"] += segment.died
            twins.seen["pickup freezes"] += len(segment.acquired)
            twins.seen["respawns"] += segment.respawned_at is not None
            if twins.frames >= until:
                break
    twins.seen.update({"frames": twins.frames, "tries": tries, "workers on translated code": twins.translated})
    return twins.seen


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("facts", nargs="+")
    parser.add_argument("--frames", type=int, default=10_000_000)
    parser.add_argument("--unbroken", type=int, default=1_000_000)
    parser.add_argument("--workers", type=int, default=10)
    args = parser.parse_args()
    with workers.pool(args.workers) as pool:
        shares = [pool.submit(compare, args.facts, args.frames // args.workers, args.unbroken, seed) for seed in range(args.workers)]
        seen = sum((share.result() for share in shares), Counter())
    kinds = {kind: {key: steps for key, steps in seen.items() if key[0] == kind} for kind in ("room", "background")}
    print(f"{game.current_name()}: the same states, RAM and pictures over {seen['frames']:,} frames, "
          f"{len(kinds['background'])} backgrounds, {len(kinds['room'])} rooms (labels)")
    print({key: count for key, count in seen.items() if isinstance(key, str)})
    print("most played rooms:", sorted(kinds["room"].items(), key=lambda r: -r[1])[:12])


if __name__ == "__main__":
    main()
