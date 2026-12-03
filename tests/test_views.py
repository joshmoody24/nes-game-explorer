"""Places as views: a grid recipe computed from a save's facts gives back the place the explorer filed it under."""
import json
import os
import shutil
import subprocess
import zlib

import checkpoints
from emulator import Emulator
from explorers import ROM
from views import Facts, Grid

FLAGS = ("--turbo --repeat-probability 0.99 --repeat-spread 0.09 --place-scheme scroll:16,32 --place-levels 4 "
         "--player-per-axis 1 --player-world --steps-per-segment 50 --keep-more none --no-stop-at-game-over "
         "--start-when-idle --start-state cache/power-on.state --seed 1 --workers 1").split()


def test_grid_view_matches_the_explorer(tmp_path):
    run = "test-views"
    shutil.rmtree(f"runs/{run}", ignore_errors=True)
    subprocess.run(["python", "-u", "go_explore.py", run, "--minutes", "0.3", *FLAGS], check=True, capture_output=True)
    try:
        config = json.load(open(f"runs/{run}/config.json"))
        positions = checkpoints.load(f"runs/{run}/checkpoint.pkl.z", raw_states=False)["positions"]
        saves = checkpoints.open_saves(run)
        emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
        grid = Grid(block=16, levels=4, player_bytes=tuple(int(b) for b in config["player_bytes"].split(",") if b),
                    x_scrolled=config["player_x_scrolled"], y_screen=config["player_y_screen"])
        checked = 0
        for i in saves.live():
            place, position = saves.places[i], positions[i]
            if place is None or place[0] != "room" or position is None:
                continue
            state = zlib.decompress(saves.states[i])
            assert tuple(place) in [tuple(p) for p in grid(Facts(emulator.view(state), emulator.scroll(state), tuple(position)))]
            checked += 1
        assert checked > 100
    finally:
        shutil.rmtree(f"runs/{run}", ignore_errors=True)
