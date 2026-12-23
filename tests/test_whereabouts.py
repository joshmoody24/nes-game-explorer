"""whereabouts.py finds the bytes a made-up game keeps its position in, whatever way it keeps it, and says so when there are none."""
from pathlib import Path
import struct

import numpy as np
import pytest

from nes import BLOCK
from reckoning import moved
import whereabouts
from whereabouts import Axis, Model, Play

SCREENS = 8  # a layer's world: a row of these
PAGE, FINE, DIRECTION, LAYER, LIVES, CLOCK, PALETTE, PLAYER, SONG, SCROLL = 40, 41, 42, 43, 44, 45, 46, 47, 48, 50
DYING = 30  # steps at the end of some tries
AWAY = 20  # Metroid names the screen it scrolls towards: the page runs ahead while the camera goes right


def played(rng, flips=False, leads=False, scrambled=False, song=False, steps=40_000):
    """Random walks over three layers of screens of random tiles, a door between layers now and then. song: only the song tells
    the layers apart, and it stops while the player lies dying."""
    world = rng.integers(1, 250, (3, 30, (SCREENS + 1) * 32)).astype(np.uint8)
    memory, scroll, tiles = np.zeros((steps, whereabouts.RAM), np.uint8), np.zeros((steps, 2), int), np.zeros((steps, 30, 32), np.uint8)
    tries = np.arange(steps) // 100
    memory[:, 100:140] = rng.integers(0, 256, (steps, 40))
    speed = 16 if flips else 8
    for n in range(steps):
        if n % 100 == 0:
            x, layer, lives, going = int(rng.integers(SCREENS)) * 256 + (0 if flips else int(rng.integers(32)) * 8), int(rng.integers(3)), int(rng.integers(4)), 0
            left = 0
        if left == 0:
            going, left = (0, int(rng.integers(5, 30))) if going else (int(rng.choice([-1, 1])), 16 if flips else int(rng.integers(5, 40)))
            if rng.random() < .1:
                layer, lives, going, left = (layer + int(rng.integers(1, 3))) % 3, int(rng.integers(4)), 0, 20
        x, left = min(max(x + going * speed, 0), (SCREENS - 1) * 256), left - 1
        direction = memory[n - 1, DIRECTION] if n % 100 and not going else int(going > 0)
        memory[n, [PAGE, FINE, DIRECTION, LAYER, LIVES, CLOCK, PALETTE]] = (x // 256 + (leads and direction == 1 and x % 256 > 0), 0 if flips else x % 256, direction, layer, lives, n % 256, 7 * layer)
        scroll[n], tiles[n] = (x % 512, 0), world[layer, :, x // 8:x // 8 + 32]
    memory[:, PLAYER] = np.arange(steps)
    if song:
        dying = (tries % 3 == 0) & (np.arange(steps) % 100 >= 100 - DYING)
        memory[:, SONG], memory[:, [LAYER, PALETTE]] = np.where(dying, 0, memory[:, LAYER] + 1), 0
        memory[dying, PLAYER] = 0
    if scrambled:
        memory[:, [PAGE, LAYER, PALETTE]] = rng.permuted(memory[:, [PAGE, LAYER, PALETTE]], axis=0)
    return Play(memory, scroll, tiles, tries, [PLAYER])


@pytest.mark.parametrize("how, axis", [
    ({}, Axis(PAGE, 1, FINE)),
    ({"flips": True}, Axis(PAGE, 1)),
    ({"leads": True}, Axis(PAGE, 1, FINE, DIRECTION, ((1, 1),)))])
def test_finds_how_a_game_keeps_its_position(how, axis):
    model, wrong = whereabouts.learned(played(np.random.default_rng(1), **how), np.random.default_rng(0))
    assert model == Model((axis, None), (LAYER,)), f"disagreement {wrong}"


def test_a_song_that_stops_as_the_player_dies_still_tells_layers_apart():
    """Zelda's (Dec 23): with the steps of dying judged as play, runs took bytes that split a cave in two."""
    model, _ = whereabouts.learned(played(np.random.default_rng(1), song=True), np.random.default_rng(0))
    assert model == Model((Axis(PAGE, 1, FINE), None), (SONG,))


def test_says_so_when_no_byte_holds_it():
    assert whereabouts.learned(played(np.random.default_rng(1), scrambled=True), np.random.default_rng(0))[0] is None


def test_a_counter_taken_for_a_layer_is_dropped_once_play_shows_it_counts():
    play = played(np.random.default_rng(1))  # LIVES changes only when the layer does, as a count of deaths would
    page = Axis(PAGE, 1, FINE)
    fooled = Model((page, None), (LAYER, LIVES))
    assert whereabouts.better(play, fooled, np.random.default_rng(0)) == Model((page, None), (LAYER,))


def test_a_layer_reached_later_is_added():
    play = played(np.random.default_rng(1))
    page = Axis(PAGE, 1, FINE)
    assert whereabouts.better(play, Model((page, None), ()), np.random.default_rng(0)) == Model((page, None), (LAYER,))


class MemoryOnly:
    """An emulator whose save states are the memory alone."""
    state_offsets = staticmethod(np.asarray)
    scroll = staticmethod(lambda state: (state[SCROLL] % 3 * 128, state[SCROLL + 1] % 3 * 120))


def memory_of(size=whereabouts.RAM, **values):
    held = np.zeros(size, np.uint8)
    for name, value in values.items():
        held[globals()[name]] = value
    return held.tobytes()


def test_nothing_is_kept_after_a_layer_change_until_the_player_moves():
    follower = whereabouts.Follower(Model((Axis(PAGE, 1, FINE), None), (SONG,)), (PLAYER,), MemoryOnly, memory_of(SONG=1, PLAYER=5), (0, 0))
    walks, dies, lies, starts_again, walks_on = (1, 6), (0, 6), (0, 6), (1, 9), (1, 10)
    def sure(song, player):
        follower.step(memory_of(SONG=song, PLAYER=player))
        return follower.sure
    assert [sure(*step) for step in (walks, dies, lies, starts_again, walks_on)] == [True, False, False, False, True]


@pytest.mark.parametrize("model", [
    Model((Axis(PAGE, 1, FINE, DIRECTION, ((1, 1), (2, -1))), None), (LAYER, SONG)),
    Model((Axis(PAGE, 1), Axis(PAGE, 16)), (LAYER,)),
    Model((None, Axis(PAGE, 2, FINE)), ()),
    Model((Axis(PAGE, 1, FINE), Axis(LIVES, 1, CLOCK, DIRECTION, ((1, 1),))), ())])
def test_a_try_is_followed_to_where_the_model_puts_it(model):
    rng = np.random.default_rng(0)
    memories = rng.integers(0, 256, (500, whereabouts.RAM)).astype(np.uint8)
    memories[:, [DIRECTION, LAYER, SONG]] %= 3
    order = rng.integers(500, size=2000)
    position, before = (1000, 2000), MemoryOnly.scroll(memories[order[0]].tobytes())
    follower = whereabouts.Follower(model, (), MemoryOnly, memories[order[0]].tobytes(), position)
    for memory in memories[order[1:]]:
        scroll = MemoryOnly.scroll(memory.tobytes())
        position, known = model.position(memory, scroll, moved(position, before, scroll, BLOCK))
        before = scroll
        follower.step(memory.tobytes())
        assert (follower.position, follower.scroll) == (position, whereabouts.scroll_at(model.text(), position, scroll))
        assert known or not follower.sure


def test_a_model_reads_back_from_its_text():
    model = Model((Axis(PAGE, 1, FINE, DIRECTION, ((1, 1),)), None), (LAYER,))
    assert whereabouts.read(model.text()) == model
    assert whereabouts.read("") is None


def test_the_lead_counts_only_between_screens():
    model = Model((Axis(PAGE, 1, FINE, DIRECTION, ((1, 1),)), None), ())
    here = lambda page, fine: model.locate({PAGE: page, FINE: fine, DIRECTION: 1}, (fine, 0))[0]
    assert here(4, 0) == (4 * 256, None) and here(5, 8) == (4 * 256 + 8, None)


def test_one_byte_can_hold_the_row_and_the_column():
    model = Model((Axis(PAGE, 1), Axis(PAGE, 16)), ())
    assert model.locate({PAGE: 0x7B}, (0, 0)) == ((0xB * 256, 7 * 240), True)
    assert model.locate({PAGE: 0x7B}, (16, 0))[1] is False  # between two screens


def test_every_layer_and_every_model_has_a_map_of_its_own():
    axes = (Axis(PAGE, 1), None)
    at = lambda model, layer: model.position({PAGE: 3, LAYER: layer}, (0, 7), (99, 7))[0]
    one, other = Model(axes, (LAYER,)), Model((Axis(PAGE, 1, FINE), None), (LAYER,))
    places = {at(one, 0), at(one, 1), at(Model(axes, ()), 0)}
    assert len(places) == 3 and all(x > 256 * 256 and y == 7 for x, y in places)
    assert whereabouts._patch(one, (0,)) != whereabouts._patch(other, (0,))


class Console:
    """An emulator whose save states are the memory, the name tables and the scroll, one after another."""
    block = staticmethod(lambda state, name: state[:whereabouts.RAM])
    nametable = staticmethod(lambda state: state[whereabouts.RAM:-8])
    scroll = staticmethod(lambda state: struct.unpack("<2i", state[-8:]))


def test_a_recorded_try_plays_back_as_it_was():
    rng = np.random.default_rng(0)
    tries = [(rng.integers(0, 255, (n, whereabouts.RAM)).astype(np.uint8), rng.integers(0, 480, (n, 2)), rng.integers(0, 255, (n, 2048)).astype(np.uint8)) for n in (30, 50)]
    recordings = whereabouts.Recordings(5, rng)
    for memory, scroll, nametable in tries:
        recordings.add(whereabouts.packed(Console, [m.tobytes() + t.tobytes() + struct.pack("<2i", *s) for m, s, t in zip(memory, scroll.tolist(), nametable)]))
    play = recordings.play(70, ())
    assert (play.memory == np.concatenate([m for m, *_ in tries])[:70]).all()
    assert (play.scroll == np.concatenate([s for _, s, _ in tries])[:70] % whereabouts.SIZE).all()
    assert (play.tiles[35] == whereabouts.visible(tries[1][2][5].tobytes(), tries[1][1][5])).all()
    assert play.tries.tolist() == [0] * 30 + [1] * 40


def test_recordings_are_an_even_draw_of_the_tries():
    kept = []
    for seed in range(200):
        recordings = whereabouts.Recordings(10, np.random.default_rng(seed))
        for number in range(100):
            if recordings.wants_next():
                recordings.add((1, number))
        kept += [number for _, number in recordings.kept]
        assert len(recordings.kept) == 10
    early = np.mean(np.array(kept) < 50)
    assert .45 < early < .55, early


CORNERS = [Path("cache") / f"lair-corner-{seed}.npz" for seed in (0, 2, 3)]


@pytest.mark.skipif(not CORNERS[0].exists(), reason="needs the play recorded in cache/ (Metroid's RAM, not in the repository)")
@pytest.mark.parametrize("corner", CORNERS, ids=lambda path: path.stem)
def test_play_from_one_corner_never_gets_a_wrong_row_byte(corner):
    """A live run's first look, at play from 433 saves in one corner of Kraid's Lair, took byte 0x0b for the map's row and
    filed by it for 2M frames (Dec 22). No answer is fine; a wrong one isn't, nor losing a right one."""
    held = np.load(corner)
    play = Play(held["memory"], held["scroll"], held["tiles"], held["tries"], [0x30E, 0x30D])
    column = Axis(0x50, 1, 0xFD, 0x49, ((0, 1), (1, 1), (3, 1)))
    right = Model((column, Axis(0x4F, 1, 0xFC, 0x49, ((1, 1), (2, 1), (3, 1)))), ())
    found, _ = whereabouts.learned(play, np.random.default_rng(0))
    assert found is None or [axis.page for axis in found.axes] == [0x50, 0x4F], found
    kept = whereabouts.better(play, right, np.random.default_rng(0))
    assert [axis.page for axis in kept.axes] == [0x50, 0x4F], kept


LOOKS = [Path("cache") / f"lair-look-{k}.npz" for k in (0, 1)]


@pytest.mark.skipif(not LOOKS[0].exists(), reason="needs the tries recorded in cache/ (Metroid's RAM, not in the repository)")
@pytest.mark.parametrize("look", LOOKS, ids=lambda path: path.stem)
def test_one_odd_screen_makes_no_layer(look):
    """What a live run's first two looks read. A few tries that died showed another picture at the map's corner, and a junk
    byte that happened to differ (0x786) was taken for a layer: the next look saw it split half of all equal pictures."""
    held = np.load(look)
    found, _ = whereabouts.learned(Play(held["memory"], held["scroll"], held["tiles"], held["tries"], [0x30E, 0x30D]), np.random.default_rng(0))
    assert [axis.page for axis in found.axes] == [0x50, 0x4F] and found.layer == (), found
