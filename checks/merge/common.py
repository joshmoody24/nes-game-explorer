"""Shared loading for the merge study: a run's live saves with their dead-reckoned camera positions and Metroid labels
(labels for scoring only; the merge itself is generic)."""
import os
import zlib
from pathlib import Path

import checkpoints
from emulator import Emulator
from explorers import ROM
from metroid import GAME_MODE, MAP_X, MAP_Y, PLAYING, area_of

CORRIDOR_ROW, CORRIDOR_COLS = 14, range(1, 11)


def emulator():
    return Emulator(os.environ["QUICKNES_CORE"], ROM)


def load(run):
    """(checkpoint data, live save indices). States stay compressed in their store."""
    data = checkpoints.load(Path("runs") / run / "checkpoint.pkl.z", raw_states=False)
    states = data["states"]
    live = [i for i in range(len(states)) if states.live(i)]
    return data, live


def state(data, i):
    return zlib.decompress(data["states"][i])


def label(memory):
    """(area, map row, map col) while playing, else ("mode", game mode)."""
    if memory[GAME_MODE] != PLAYING:
        return ("mode", int(memory[GAME_MODE]))
    return (area_of(memory), int(memory[MAP_Y]), int(memory[MAP_X]))


def in_corridor(lab):
    return lab[0] == 0 and lab[1] == CORRIDOR_ROW and lab[2] in CORRIDOR_COLS
