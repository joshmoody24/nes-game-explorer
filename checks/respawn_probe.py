"""Usage: python -m checks.respawn_probe <game-over state> <x> <y> [tries]
Does explorers.explore flag a respawn (respawned_at) from a save in a game over? Tries from power-on first learn the
start corridor's anchors (true frame); then tries from the game-over state (dead-reckoned at x, y) with those anchors,
and with none. Counts tries whose respawned_at fired and where their kept saves sit."""
import os
import sys

import numpy as np

from emulator import Emulator
from explorers import ROM, Settings, explore, place_of_state
from shared_places import Known


def tries(emulator, state, position, anchors, count, seed):
    settings = Settings()
    place = place_of_state(emulator, state, settings)
    fired, ys = 0, []
    for k in range(count):
        segment = explore(emulator, np.random.default_rng(seed + k), settings, Known(), 0, state, 0, place, position, None, anchors)
        fired += segment.respawned_at is not None
        ys += [p[1] for *_, p in segment.found.values() if p is not None]
    return fired, ys


def main():
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    game_over = open(sys.argv[1], "rb").read()
    position = (int(sys.argv[2]), int(sys.argv[3]))
    count = int(sys.argv[4]) if len(sys.argv) > 4 else 20
    anchors = {}
    tries(emulator, open("cache/power-on.state", "rb").read(), None, anchors, count, 0)
    trusted = sum(o is not None for o in anchors.values())
    for name, given in (("power-on anchors", dict(anchors)), ("no anchors", {})):
        fired, ys = tries(emulator, game_over, position, given, count, 1000)
        print(f"{name} ({trusted} trusted looks): respawned_at fired in {fired}/{count} tries; kept saves {len(ys)}, "
              f"y range {min(ys, default=None)}..{max(ys, default=None)}", flush=True)


if __name__ == "__main__":
    main()
