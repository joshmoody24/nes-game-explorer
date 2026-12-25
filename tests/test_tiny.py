"""Our own tiny game (tiny/README.md), from power-on to its ending: by a written line of buttons, and by the real explorer. That the path runs is all this shows."""
import numpy as np
import pytest

import listening
import pocket
from emulator import switched_on
from tiny import build
from tiny.play import play

WRITTEN = (build.HERE / "winning_line.txt").read_text()
lines = lambda text: [line.split() for line in text.splitlines() if not line.startswith("#")]
LINE = lines(WRITTEN)
ENDING = next(k for k, line in enumerate(LINE) if line == ["3700"])  # from here on it only waits


@pytest.fixture(params=["nes", "pocket"])
def game(tmp_path, request, monkeypatch):
    """The game with these knobs, just switched on, and where its values are."""
    def begun(**knobs):
        rom, addresses = build.built(request.param, **knobs)
        file = tmp_path / f"tiny.{request.param}"
        file.write_bytes(rom)
        emulator = switched_on(str(file))
        emulator.load(emulator.power_on)
        monkeypatch.setattr(listening, "CONSOLE", emulator.console)  # which else are those of this process's game
        monkeypatch.setattr(listening, "button_mask", emulator.console.button_mask)
        return emulator, lambda name: int(emulator.memory()[addresses[name]])
    return begun


def press(emulator, lines):
    """The lines name the NES's buttons; the pocket console has one that shoots."""
    named = lambda name: name if name in emulator.console.BUTTONS else emulator.console.ACTION[0]
    for *names, frames in lines:
        emulator.run(emulator.console.button_mask(*map(named, names)), int(frames))


def test_the_written_line_beats_the_game(game):
    emulator, value = game()
    press(emulator, LINE[:ENDING])
    assert (value("boots"), value("dead"), value("open")) == (1, 3, 1)
    scene = emulator.save()
    assert listening.beaten(emulator, scene)[0]
    emulator.load(scene)
    press(emulator, LINE[ENDING:])
    assert listening.beaten(emulator, emulator.save())[0]  # its last picture stays


def test_halfway_over_the_ledge_is_no_win(game):
    """Only DOWN does anything there, and a shot flies by: a run stopped as won, no boss dead (Dec 24)."""
    emulator, value = game()
    press(emulator, lines(WRITTEN.split("# A ledge")[0]))
    press(emulator, [["DOWN", "24"], ["UP", "4"], ["UP", "B", "4"]])
    assert (value("y"), value("shot_way")) == (188, value("facing"))
    assert not listening.beaten(emulator, emulator.save())[0]


def test_the_pocket_consoles_look_is_its_tiles():
    state = bytes(pocket.MEMORY + pocket.TILES + 100)
    look = lambda at: pocket.Layout(state).look(state[:at] + b"#" + state[at + 1:], (0, 0))
    assert look(pocket.MEMORY - 1) == look(pocket.MEMORY + pocket.TILES) != look(pocket.MEMORY) != look(pocket.MEMORY + pocket.TILES - 1)


@pytest.mark.parametrize("memory_moves, picture_moves", [(True, True), (True, False), (False, True)])
def test_an_ending_moves_its_memory_and_its_picture(memory_moves, picture_moves):
    """A game that hangs moves only one of them at most."""
    class Waiting:
        def load(self, state):
            self.frames = 0

        def run(self, buttons, frames, picture=False):
            self.frames += frames
        memory = lambda self: np.full(8, self.frames * memory_moves)  # more bytes than a hung game may still change
        picture = lambda self: np.array([self.frames * picture_moves])
    assert listening.moves_by_itself(Waiting(), None, 10) == (memory_moves and picture_moves)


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


NO_BOSSES, BOTH = {"BOSSES": 0}, 3  # `dead` once both bosses are


@pytest.mark.parametrize("console", ["nes", "pocket"])
def test_the_explorer_gets_to_the_ending(tmp_path, console):
    """The game with nothing to kill: down through an open door, mostly in two to five chunks."""
    came = play(tmp_path, most=4e6, chunk=1e4, growth=3, workers=2, knobs=NO_BOSSES, console=console)
    assert came["won"], f"not beaten in {came['frames']:,} frames"
    assert came["ending"]["at_the_end"], "stopped as won before the ending"
    assert came["log"].count("resumed ") == came["chunks"] - 1
    with pytest.raises(ValueError):
        play(tmp_path)


# Bosses that one and two shots kill: at 5 and 6 the explorer never won in 30M frames (FINDINGS, "The tiny game").
EASY_BOSSES = {"BOSS_HEALTH": 1}
HEALTH = ("--dream", "--lasting-changes", "--item-age")  # with these it wins at 5 and 6 too


@pytest.mark.parametrize("console, flags", [("nes", ()), ("nes", ("--goals",)), ("nes", HEALTH), ("pocket", ())])
def test_the_explorer_beats_the_whole_game_though_killed_on_the_way(tmp_path, console, flags):
    came = play(tmp_path, most=100e6, flags=flags, knobs=EASY_BOSSES, kill=True, console=console)
    assert came["won"], f"not beaten in {came['frames']:,} frames"
    assert (came["ending"]["at_the_end"], came["ending"]["dead"], came["ending"]["boots"], came["ending"]["open"]) == (True, BOTH, 1, 1)
    assert "KILLED" in came["log"], f"won in {came['chunks']} chunks, before the one to kill"
    after = came["log"].split("KILLED")[1]
    assert "resumed" in after
    assert flags != ("--goals",) or "NEXT  asking" in came["log"]
    assert flags != HEALTH or "DREAM levels: " in after
