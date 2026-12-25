"""A game that a save and load knocks off its course is refused (go_explore.first_drift)."""
import os

import pytest

from test_core import GAMES, run

DRIFT = """
import game, go_explore, workers
print(go_explore.first_drift(workers.emulator(), game.current().start_game(workers.emulator())))
"""

EXPLORE_PROGRAM = """
import dataclasses, sys
import game, go_explore, nes
from pathlib import Path
from waiting_roms import rom
Path(sys.argv[2]).write_bytes(rom(int(sys.argv[1])))
go_explore.ROM = sys.argv[2]
go_explore.GAME = dataclasses.replace(game.current(), start_game=nes.start_game)
sys.argv[1:] = ["drifts", "--minutes", "0.01", "--workers", "1"]
try:
    go_explore.main()
except SystemExit as refusal:
    print(refusal)
"""


@pytest.mark.parametrize("name", GAMES)
def test_the_games_we_explore_play_the_same_through_saves_and_loads(name):
    import game
    if not os.path.exists(game.load(name).rom):
        pytest.skip(f"no ROM for {name}")
    assert run(DRIFT, EXPLORER_GAME=name) == "None\n"


def test_a_game_on_the_sound_chips_frame_interrupt_is_refused(tmp_path):
    assert "changes when it is saved and loaded" in run(EXPLORE_PROGRAM, 0, tmp_path / "program.nes")
