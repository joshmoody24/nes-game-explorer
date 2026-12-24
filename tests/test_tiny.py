"""Our own tiny game (tiny/README.md), from power-on to its ending: by a written line of buttons, and by the real explorer. That the path runs is all this shows."""
import os

import pytest

import listening
from emulator import Emulator, button_mask
from tiny import build
from tiny.play import play

LINE = [line.split() for line in (build.HERE / "winning_line.txt").read_text().splitlines() if not line.startswith("#")]
ENDING = next(k for k, line in enumerate(LINE) if line == ["3700"])  # from here on it only waits


@pytest.fixture
def game(tmp_path):
    """The game with these knobs, just switched on, and where its values are."""
    def switched_on(**knobs):
        rom, addresses = build.built(**knobs)
        (tmp_path / "tiny.nes").write_bytes(rom)
        emulator = Emulator(os.environ["QUICKNES_CORE"], str(tmp_path / "tiny.nes"))
        emulator.load(emulator.power_on)
        return emulator, lambda name: int(emulator.memory()[addresses[name]])
    return switched_on


def press(emulator, lines):
    for *names, frames in lines:
        emulator.run(button_mask(*names), int(frames))


def test_the_written_line_beats_the_game(game):
    emulator, value = game()
    press(emulator, LINE[:ENDING])
    assert (value("boots"), value("dead"), value("open")) == (1, 3, 1)
    scene = emulator.save()
    assert listening.beaten(emulator, scene)[0]
    emulator.load(scene)
    press(emulator, LINE[ENDING:])
    assert listening.beaten(emulator, emulator.save())[0]  # its last picture stays


STRAIGHT_DOWN = [["120"], ["START", "5"], ["60"], ["DOWN", "400"]]  # from the start through the last door


@pytest.mark.parametrize("bosses, won", [(0, True), (1, False), (2, False)])
def test_the_last_door_waits_for_every_boss_there_is(game, bosses, won):
    emulator, _ = game(BOSSES=bosses)
    press(emulator, STRAIGHT_DOWN)
    assert listening.beaten(emulator, emulator.save())[0] == won


def test_no_energy_ends_in_a_game_over_that_wants_start(game):
    emulator, value = game(MOST_ENERGY=1)
    press(emulator, [["120"], ["START", "5"], ["60"], ["RIGHT", "180"], ["4000"]])  # among the spikes until the walker comes by
    assert value("energy") == 0 and not listening.beaten(emulator, emulator.save())[0]
    press(emulator, [["START", "5"], ["60"]])
    assert (value("energy"), value("room")) == (1, 4)
