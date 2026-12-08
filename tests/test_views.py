"""Places as views: a grid recipe computed from a save's facts gives back the place the explorer filed it under."""
import json
import os
import shutil
import subprocess

import checkpoints
from emulator import Emulator
from explorers import ROM
from places import is_items
from views import Facts, Grid

FLAGS = "--start-state cache/power-on.state --seed 1 --workers 1".split()


def test_grid_view_matches_the_explorer(tmp_path):
    run = "test-views"
    shutil.rmtree(f"runs/{run}", ignore_errors=True)
    subprocess.run(["python", "-u", "go_explore.py", run, "--minutes", "0.3", "--checkpoint", *FLAGS], check=True, capture_output=True)
    try:
        config = json.load(open(f"runs/{run}/config.json"))
        positions = checkpoints.load(f"runs/{run}/checkpoint.pkl.z", raw_states=False)["positions"]
        saves = checkpoints.open_saves(run)
        emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
        grid = Grid(block=16, player_bytes=tuple(int(b) for b in config["player_bytes"].split(",") if b),
                    x_scrolled=config["player_x_scrolled"], y_screen=config["player_y_screen"])
        checked = 0
        for i in saves.live():
            place, position = saves.places[i], positions[i]
            if place is None or place[0] != "scroll" or position is None:
                continue
            state = saves.state(i)
            spot = tuple(part for part in place if not is_items(part))  # the item set is its own part, not the grid's
            assert spot in [tuple(p) for p in grid(Facts(emulator.view(state), emulator.scroll(state), tuple(position)))]
            checked += 1
        assert checked > 100
    finally:
        shutil.rmtree(f"runs/{run}", ignore_errors=True)
