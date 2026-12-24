"""find_game_position.py finds the bytes a made-up game keeps its position in, whatever way it keeps it, and says so when there are none."""
from pathlib import Path

import numpy as np
import pytest

import find_game_position
from find_game_position import Play
from game_position import Axis, Model

SCREENS = 8  # a layer's world: a row of these
ROOM, PAGE, FINE, DIRECTION, LAYER, LIVES, CLOCK, PALETTE, PLAYER, SONG = 39, 40, 41, 42, 43, 44, 45, 46, 47, 48
DYING = 30  # steps at the end of some tries
AWAY = 20  # Metroid names the screen it scrolls towards: the page runs ahead while the camera goes right


def played(rng, flips=False, leads=False, scrambled=(), song=False, steps=40_000):
    """Random walks over three layers of screens of random tiles, a door between layers now and then, reached before it opens. song: only the song tells
    the layers apart, and it stops while the player lies dying."""
    world = rng.integers(1, 250, (3, 30, (SCREENS + 1) * 32)).astype(np.uint8)
    memory, scroll, tiles = np.zeros((steps, find_game_position.RAM), np.uint8), np.zeros((steps, 3), int), np.zeros((steps, 30, 32), np.uint8)
    tries = np.arange(steps) // 100
    memory[:, 100:140] = rng.integers(0, 256, (steps, 40))
    speed = 16 if flips else 8
    for n in range(steps):
        if n % 100 == 0:
            x, layer, lives, going = int(rng.integers(SCREENS)) * 256 + (0 if flips else int(rng.integers(32)) * 8), int(rng.integers(3)), int(rng.integers(4)), 0
            left = 0
        if left == 0:
            stood = not going
            going, left = (0, int(rng.integers(5, 30))) if going else (int(rng.choice([-1, 1])), 16 if flips else int(rng.integers(5, 40)))
            if stood and rng.random() < .2:  # from a run straight through a door, two looks would differ in layer as if walked: rare in the three games
                layer, lives, going, left = (layer + int(rng.integers(1, 3))) % 3, int(rng.integers(4)), 0, 20
        x, left = min(max(x + going * speed, 0), (SCREENS - 1) * 256), left - 1
        direction = memory[n - 1, DIRECTION] if n % 100 and not going else int(going > 0)
        memory[n, [PAGE, FINE, DIRECTION, LAYER, LIVES, CLOCK, PALETTE]] = (x // 256 + (leads and direction == 1 and x % 256 > 0), 0 if flips else x % 256, direction, layer, lives, n % 256, 7 * layer)
        scroll[n], tiles[n] = (x % 512, 0, x), world[layer, :, x // 8:x // 8 + 32]
    # Each room's number tells the layers apart too, but changes from room to room.
    memory[:, ROOM] = np.random.default_rng(9).permutation(3 * SCREENS)[memory[:, LAYER].astype(int) * SCREENS + scroll[:, 2] // 256]
    memory[:, PLAYER] = np.arange(steps)
    if song:
        dying = (tries % 3 == 0) & (np.arange(steps) % 100 >= 100 - DYING)
        memory[:, SONG], memory[:, [ROOM, LAYER, PALETTE]] = np.where(dying, 0, memory[:, LAYER] + 1), 0
        memory[dying, PLAYER] = 0
    if scrambled:
        memory[:, scrambled] = rng.permuted(memory[:, scrambled], axis=0)
    return Play(memory, scroll[:, :2], tiles, tries, [PLAYER])


@pytest.mark.parametrize("how, axis", [
    ({}, Axis(PAGE, 1, FINE)),
    ({"flips": True}, Axis(PAGE, 1)),
    ({"leads": True}, Axis(PAGE, 1, FINE, DIRECTION, ((1, 1),)))])
def test_finds_how_a_game_keeps_its_position(how, axis):
    model = find_game_position.learned(played(np.random.default_rng(1), **how), np.random.default_rng(0))
    assert model == Model((axis, None), (LAYER,))


def test_two_draws_that_dont_agree_are_no_answer(monkeypatch):
    """One look of two at Zelda's Z1 (40M frames) took a byte that puts 62% of a grown run's steps wrong; the other was right."""
    right, junk = Model((Axis(PAGE, 1, FINE), None), (LAYER,)), Model((Axis(PAGE, 1, FINE), None), (CLOCK,))
    monkeypatch.setattr(find_game_position, "learned", lambda play, rng: play)
    asked = lambda *models: find_game_position.agreed(iter(models), None)
    assert asked(right, right) == right
    assert asked(right, junk) is asked(right, None) is asked(None, right) is asked(None, None) is None


def test_an_axis_seen_crossing_too_few_screens_is_no_answer():
    """Taken for one the camera never crosses, every row of the map would be one. (Where it never crossed any, nothing can tell: Metroid at 10M.)"""
    play = played(np.random.default_rng(1), steps=600)
    assert find_game_position.page_axis(play, 0) is False and find_game_position.page_axis(play, 1) is None
    assert find_game_position.learned(play, np.random.default_rng(0)) is None


def test_a_song_that_stops_as_the_player_dies_still_tells_layers_apart():
    """Zelda's (Dec 23): with the steps of dying judged as play, runs took bytes that split a cave in two."""
    model = find_game_position.learned(played(np.random.default_rng(1), song=True), np.random.default_rng(0))
    assert model == Model((Axis(PAGE, 1, FINE), None), (SONG,))


@pytest.mark.parametrize("scrambled", [[ROOM, PAGE], [ROOM, LAYER, PALETTE]], ids=["the page", "only what tells the layers apart"])
def test_says_so_when_no_byte_holds_it(scrambled):
    assert find_game_position.learned(played(np.random.default_rng(1), scrambled=scrambled), np.random.default_rng(0)) is None


class Counting:
    """A console whose state counts the steps pressed since its save: the save's number, then the count, over and over."""
    def load(self, state):
        self.now = np.frombuffer(state, np.uint8).copy()

    def run(self, buttons, frames):
        self.now[1::2] += 1

    save = lambda self: self.now.tobytes()
    block = staticmethod(lambda state, name: state[:find_game_position.RAM])
    nametable = staticmethod(lambda state: state[:2048])
    scroll = staticmethod(lambda state: (state[1] % 8 * 8, 0))


def test_play_is_read_off_the_console_try_by_try(monkeypatch):
    save = lambda number: np.tile(np.array([number, 0], np.uint8), 1024).tobytes()
    monkeypatch.setattr(find_game_position, "STEPS", 1000)
    play = find_game_position.random_play(Counting(), lambda rng: save(int(rng.integers(1, 9))), np.random.default_rng(0), [1, 5000])
    assert len(play.tries) == 1000 and play.tries[-1] > 3
    for number in range(play.tries[-1] + 1):
        its = play.memory[play.tries == number]
        assert len(set(its[:, 0])) == 1 and its[:, 1].tolist() == [n % 256 for n in range(len(its))]
    assert (play.scroll[:, 0] == play.memory[:, 1].astype(int) % 8 * 8).all()
    assert (play.tiles[7] == find_game_position.visible(play.memory[7].tobytes(), tuple(play.scroll[7].tolist()))).all()


GAMES = {"zelda-C1": ([235, 235], (1545,)), "smb-B1": ([1818, None], (231,)), "smb-S1-1.25M": ([1818, None], (231,)), "metroid-P1-20M": None, "metroid-F1-20M": ([80, 79], ())}


@pytest.mark.parametrize("name", GAMES)
def test_finds_the_bytes_of_real_games_or_none(name):
    """Zelda's twin screens, and one byte for its row and column; Mario's black screens between levels: what a made-up game here doesn't have.
    Metroid's young run P1, whose best page byte explains too little: taken anyway, it merged 38% of a grown run's steps."""
    if not (path := Path("cache") / f"position-{name}.npz").exists():
        pytest.skip("needs the play recorded in cache/ (the games' RAM, not in the repository)")
    held = np.load(path)
    found = find_game_position.learned(Play(held["memory"], held["scroll"], held["tiles"], held["tries"], held["player"]), np.random.default_rng(0))
    assert (found and ([axis and axis.page for axis in found.axes], found.layer)) == GAMES[name]


CORNERS = [Path("cache") / f"lair-corner-{seed}.npz" for seed in (0, 2, 3)]


@pytest.mark.skipif(not CORNERS[0].exists(), reason="needs the play recorded in cache/ (Metroid's RAM, not in the repository)")
@pytest.mark.parametrize("corner", CORNERS, ids=lambda path: path.stem)
def test_play_from_one_corner_never_gets_a_wrong_row_byte(corner):
    """A live run's first look, at play from 433 saves in one corner of Kraid's Lair, took byte 0x0b for the map's row and
    filed by it for 2M frames (Dec 22). No answer is fine; a wrong one isn't, nor losing a right one."""
    held = np.load(corner)
    play = Play(held["memory"], held["scroll"], held["tiles"], held["tries"], [0x30E, 0x30D])
    found = find_game_position.learned(play, np.random.default_rng(0))
    assert found is None or [axis.page for axis in found.axes] == [0x50, 0x4F], found


LOOKS = [Path("cache") / f"lair-look-{k}.npz" for k in (0, 1)]


@pytest.mark.skipif(not LOOKS[0].exists(), reason="needs the tries recorded in cache/ (Metroid's RAM, not in the repository)")
@pytest.mark.parametrize("look", LOOKS, ids=lambda path: path.stem)
def test_one_odd_screen_makes_no_layer(look):
    """What a live run's first two looks read. A few tries that died showed another picture at the map's corner, and a junk
    byte that happened to differ (0x786) was taken for a layer: the next look saw it split half of all equal pictures."""
    held = np.load(look)
    found = find_game_position.learned(Play(held["memory"], held["scroll"], held["tiles"], held["tries"], [0x30E, 0x30D]), np.random.default_rng(0))
    assert [axis.page for axis in found.axes] == [0x50, 0x4F] and found.layer == (), found
