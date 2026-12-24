"""
Finds the bytes in which a game itself keeps the camera's position (game_position.Model), from play alone: no addresses, no game knowledge.

A page byte steps by a fixed amount each time the camera has crossed a screen; the fine byte holds the scroll; the layer byte differs where one
position shows two pictures. Where no byte accounts for what the camera and the screen did, there is no answer. Nor is there one when two draws
of play say different things.

It plays from a run's live saves, so it knows only the ground that run had reached: two draws from a young run can be wrong and agree (Metroid at
10M frames; FINDINGS "Position given at the start").

Usage: EXPLORER_GAME=<game> python find_game_position.py <facts file> <run id> [--keep]
prints the model for go_explore --game-position, or fails; --keep: also writes it to the game's folder, for --game-position stored.
"""
import one_thread  # noqa: F401  (first: before numpy loads)

import argparse
import contextlib
import json
import os
import sys
from pathlib import Path

import numpy as np

import facts
import game
import go_explore
import states
from controls import FRAMES_PER_STEP, actions, pickable
from emulator import Emulator
from explorers import Settings, drawn_try, odds_of
from game_position import Axis, Model, stored_file
from looks import visible
from nes import SCREEN_SIZE, player_indices

SIZE, TILE = np.array(SCREEN_SIZE), 8
RAM = 2048  # the console's own memory: cartridge memory isn't searched
SPRITES = slice(0x200, 0x300)  # where most games keep the sprites to draw (nes.SPRITE_PAGE): drawn from the position, not it

STEPS = 200_000  # of play a draw reads
LOOK = 10  # steps the camera and the picture stand still, the player moving, for a look at one place
SAME, ANOTHER = .05, .25  # share of its tiles in which a picture differs: less is the same picture, more is another
ENOUGH_TURNS = 20  # crossed screens before an axis is judged: fewer, but some, is no answer
ACCOUNTS_FOR = .85  # share of crossed screens, and of moves within one, a page byte must explain (right ones 0.91 and up)
WRONG_MOST = .05  # share of pairs of looks a position may file wrong (right ones 0.02 at most)
LAYER_FROM = .01  # share of pairs at one position that show two pictures before a layer is looked for (a door opened, a wall gone: less)


def random_play(emulator, saves, rng, player):
    """STEPS steps of random play as a Play, one try after another, each from one of saves (rng -> a raw state). player: see Play."""
    buttons, at, number = actions(True), 0, 0
    memory, scroll = np.zeros((STEPS, RAM), np.uint8), np.zeros((STEPS, 2), int)
    tiles, tries = np.zeros((STEPS, 30, 32), np.uint8), np.zeros(STEPS, int)
    while at < STEPS:
        state = saves(rng)
        emulator.load(state)
        length, presses = drawn_try(rng, odds_of(rng.normal(0, 1, pickable(buttons))), Settings())
        for _, press in zip(range(min(length, STEPS - at)), presses):
            memory[at], scroll[at], tries[at] = np.frombuffer(emulator.block(state, "LRAM"), np.uint8), emulator.scroll(state), number
            tiles[at] = visible(emulator.nametable(state), tuple(scroll[at].tolist()))
            emulator.run(buttons[press], FRAMES_PER_STEP)
            state, at = emulator.save(), at + 1
        number += 1
    return Play(memory, scroll, tiles, tries, [b for b in player if b < RAM])


def wrap(d, size=256):
    """d the short way round."""
    return (d + size // 2) % size - size // 2


def differing(tiles, a, b):
    return (tiles[a] != tiles[b]).mean((1, 2))


class Play:
    """Steps of play, a row each: memory, the hardware scroll, the tiles on screen and the try; and the looks in it (LOOK), by their first
    step: a try may die within one. player: the bytes the player's own position is in (Settings.player_bytes), if known."""

    def __init__(self, memory, scroll, tiles, tries, player=()):
        self.memory, self.tiles, self.tries, self.scroll = memory, tiles, tries, scroll % SIZE
        begins = np.diff(tries, prepend=-1) != 0
        moves = np.where(begins[:, None], 0, wrap(np.diff(self.scroll, axis=0, prepend=self.scroll[:1]), SIZE))
        self.travelled = np.cumsum(moves, 0)  # the camera's, each move the short way round
        self.stay = stay = np.cumsum(begins | moves.any(1))
        blank = np.array([np.bincount(picture).max() for picture in tiles.reshape(len(tiles), -1)]) > (1 - SAME) * tiles[0].size
        self.blanks = np.cumsum(blank)
        first = np.flatnonzero(stay[LOOK:] == stay[:-LOOK])
        last, player = first + LOOK, list(player) or slice(None)
        played = (memory[first][:, player] != memory[last][:, player]).any(1)  # not in a menu, nor dying (Zelda's song stops then)
        self.looks = first[played & (differing(tiles, first, last) < SAME)]

    def walks(self):
        """(a, b, screens): from the last look before each move of the camera to the first after, and the screens it crossed, across and down. Left out: past a blank
        screen (a death, a new level), and to a screen that looks the same (one that leads back to itself, or a twin: no evidence)."""
        a, b = self.looks[:-1], self.looks[1:]
        screens = (self.scroll[a] + self.travelled[b] - self.travelled[a]) // SIZE
        use = (self.stay[a] != self.stay[b]) & (self.tries[a] == self.tries[b]) & (self.blanks[a] == self.blanks[b]) & ~(screens.any(1) & (differing(self.tiles, a, b) < SAME))
        return a[use], b[use], screens[use]


def learned(play, rng):
    """The game's Model, or None."""
    axes = [page_axis(play, k) for k in (0, 1)]
    return None if False in axes or not any(axes) else with_layer(play, Model(tuple(axes)), rng)


def page_axis(play, k):
    """How the game keeps axis k (Axis): None where the camera never crossed a screen; False if it did, but too seldom to judge by, or no byte
    accounts for it."""
    a, b, screens = play.walks()
    use = screens[:, 1 - k] == 0
    a, b, screens = a[use], b[use], screens[use, k]
    turned = screens != 0
    if turned.sum() < ENOUGH_TURNS:
        return False if turned.any() else None
    changes = wrap(play.memory[b].astype(np.int16) - play.memory[a])
    steps = np.array([most_common_but_0(column) for column in (changes[turned] * np.sign(screens[turned])[:, None]).T])
    off = changes - steps * screens[:, None]  # what a page byte that steps so leaves unexplained
    explained = lambda off: np.minimum((off[turned] == 0).mean(0), (off[~turned] == 0).mean(0) if (~turned).any() else 1)
    plain = explained(off) * (steps != 0)
    plain[SPRITES] = 0

    def judged(page):
        """(the share explained, the Axis) of page, with a lead where that explains more."""
        step = int(steps[page])
        flag, leads = lead_of(play, k, a, b, off[:, page] / step)
        ahead = lambda at: leads[play.memory[at, flag]] * (play.scroll[at, k] > 0)
        led = explained(off[:, page] - step * (ahead(b) - ahead(a)))
        if led > plain[page]:
            return led, Axis(page, step, fine, flag, tuple((v, int(leads[v])) for v in np.flatnonzero(leads).tolist()))
        return plain[page], Axis(page, step, fine)

    fine = fine_byte(play, k)
    share, axis = max((judged(page) for page in np.argsort(-plain, kind="stable")[:12].tolist() if plain[page]), key=lambda found: found[0], default=(0, None))
    return axis if share >= ACCOUNTS_FOR else False


def most_common_but_0(changes):
    return np.bincount(changes[changes != 0] + 128, minlength=129).argmax() - 128 if changes.any() else 0


def fine_byte(play, k):
    """The byte that holds the scroll along axis k, or None where the camera always rests at 0."""
    at = play.looks[play.scroll[play.looks, k] != 0]
    follows = (abs(play.memory[at].astype(np.int16) - play.scroll[at, k, None] % 256) <= 1).mean(0) if len(at) else np.zeros(1)
    return int(follows.argmax()) if follows.max() > .9 else None


def lead_of(play, k, a, b, off):
    """(the byte whose value best says how many screens the page runs ahead while the camera is between two, [256] by how many). A game may name
    the screen it scrolls towards. off: what each move from a to b leaves unexplained, in screens; where one end is at rest it is the other's lead."""
    between_a, between_b = play.scroll[a, k] > 0, play.scroll[b, k] > 0
    at = np.r_[b[between_b & ~between_a], a[between_a & ~between_b]]
    ahead = np.r_[off[between_b & ~between_a], -off[between_a & ~between_b]]
    one = abs(ahead) <= 1
    counts = np.zeros((RAM, 256, 3), int)
    np.add.at(counts, (np.arange(RAM), play.memory[at[one]], ahead[one, None].astype(int) + 1), 1)
    few = counts.any(2).sum(1) <= 8  # a direction, a mode: a byte of many values explains anything
    flag = int((counts.max(2).sum(1) * few).argmax())
    return flag, np.where(counts[flag].any(1), counts[flag].argmax(1) - 1, 0)


def with_layer(play, model, rng):
    """model with the byte that tells apart the looks at one position that show two pictures, if there are such; None if it doesn't add up."""
    camera = np.stack(model.locate(play.memory.T, play.scroll.T)[0], 1)
    a, b = pairs_at_one_spot(play, camera, rng)
    difference = differing(play.tiles, a, b)
    another, same = difference > ANOTHER, difference < SAME
    if another.mean() <= LAYER_FROM:
        return model
    a, b, another = a[another | same], b[another | same], another[another | same]
    wrong = np.array([((play.memory[a, byte] != play.memory[b, byte]) != another).mean() for byte in range(RAM)])
    a, b, screens = play.walks()
    walked = screens.any(1)
    wrong += (play.memory[a[walked]] != play.memory[b[walked]]).mean(0)  # nobody walks from layer to layer
    return Model(model.axes, (int(wrong.argmin()),)) if wrong.min() <= WRONG_MOST else None


def pairs_at_one_spot(play, camera, rng):
    """(a, b): looks of different tries that camera ([steps, 2]) says are at the same tile, each with one other, drawn evenly."""
    looks = rng.permutation(play.looks)
    spots = camera[looks] // TILE @ (1, 1 << 24)
    order = np.argsort(spots, kind="stable")
    a, b = looks[order][:-1], looks[order][1:]
    beside = (np.diff(spots[order]) == 0) & (play.tries[a] != play.tries[b])
    return a[beside], b[beside]


def agreed(plays, rng):
    """The Model that every one of plays gives by itself, or None: one draw may take a junk byte."""
    models = {learned(play, rng) for play in plays}
    return models.pop() if len(models) == 1 else None


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("facts")
    parser.add_argument("run", type=int)
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args(argv)
    say = lambda line: print(line, file=sys.stderr, flush=True)
    emulator = Emulator(os.environ["QUICKNES_CORE"], game.current().rom)
    with contextlib.redirect_stdout(sys.stderr):  # stdout is the model alone
        settings, _ = go_explore.player_settings(emulator, game.current().start_game(emulator), Settings())
    connection = facts.reader(args.facts)
    states.use(connection)
    live = [row for row, in connection.execute("SELECT row FROM states WHERE run = ? ORDER BY row", (args.run,))]
    if not live:
        raise SystemExit(f"{args.facts} holds no live saves of run {args.run}")
    any_state = lambda rng: states.unpack(connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (args.run, int(rng.choice(live)))).fetchone()[0])
    at, = connection.execute("SELECT max(at_frames) FROM tallies WHERE run = ?", (args.run,)).fetchone()  # a start (starts.py) holds no tries to count
    age = f"run {args.run}, {'of unknown age' if at is None else f'{at / 1e6:.0f}M frames old'}, {len(live):,} live saves"
    rng = np.random.default_rng(0)
    model = agreed((random_play(emulator, any_state, rng, player_indices(settings.player_bytes)) for _ in range(2)), rng)
    if model is None:
        raise SystemExit(f"nothing found from {age}")
    say(f"found from {age}. It has seen no other ground: from a young run it can be wrong without a sign")
    if args.keep:
        stored_file().write_text(json.dumps(json.loads(model.text()) | {"found in": f"{Path(args.facts).name}, {age}"}, sort_keys=True) + "\n")
        say(f"written to {stored_file()}")
    print(model.text())


if __name__ == "__main__":
    main()
