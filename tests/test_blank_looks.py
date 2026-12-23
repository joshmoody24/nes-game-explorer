"""--blank-looks: a save showing no sprite is as common as its background's colours, not as every blank screen (nes.shown_look)."""
import numpy as np
import pytest

import go_explore
from archive import Archive
from choice import Choice
from nes import NO_SPRITES, shown_look
from states import Store

PLACES = [("scroll", 1, y, 256, 17) for y in range(4)]
TEXT, COLOURS, OFF_SCREEN = 40, 960, 1984  # bytes of the name tables: a tile, a colour area, one of the table not on screen


class Screen:
    """An emulator whose states are the sprite page and the two name tables."""

    def view(self, state):
        return np.frombuffer(state, np.uint8)

    def nametable(self, state):
        return state[256:]

    def scroll(self, state):
        return 0, 0


def state(sprite=None, **background):
    sprites = np.full(256, 0xFF, np.uint8)
    if sprite is not None:
        sprites[:2] = 100, sprite
    tables = np.zeros(2048, np.uint8)
    for byte, value in background.items():
        tables[{"text": TEXT, "colours": COLOURS, "off_screen": OFF_SCREEN}[byte]] = value
    return sprites.tobytes() + tables.tobytes()


@pytest.fixture(autouse=True)
def sprites_first(monkeypatch):
    monkeypatch.setattr("nes.SPRITE_PAGE", np.arange(256))


def test_only_a_blank_screen_takes_its_look_from_the_background_and_neither_text_nor_what_is_off_screen_changes_it():
    look = lambda s, blank_looks=True: shown_look(Screen(), s, blank_looks)
    assert look(state(), False) == look(state(colours=1), False) == NO_SPRITES
    assert look(state()) == look(state(text=1)) == look(state(off_screen=1)) != look(state(colours=1))
    assert look(state(5)) == look(state(5, colours=1)) == look(state(5), False)


def test_blank_saves_of_an_older_run_get_their_background_look_on_resume():
    archive = Archive(states=Store(None))
    game_overs, room, in_play = [state(text=1), state(text=2)], state(colours=1), state(5)
    for place, shown in zip(PLACES, [*game_overs, room, in_play]):
        archive.offer(place, shown, (), look=shown_look(Screen(), shown, False))
    weights = lambda: Choice(archive).weights(np.arange(4)) * 12 / np.array([3, 6, 9, 12])  # its place's age aside
    before = weights()
    go_explore.relook(archive, Screen())
    assert (weights() / before).tolist() == pytest.approx([3 / 2, 3 / 2, 3, 1])
    after = weights().tolist()
    go_explore.relook(archive, Screen())
    assert weights().tolist() == after


def test_off_unless_asked_and_pinned():
    policy = lambda *args: go_explore.policy_of(go_explore.parse_arguments(["test", *args])[0])
    assert not policy().blank_looks
    assert policy("--blank-looks").blank_looks
