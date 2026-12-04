"""
Pictures of the top of each stuck archive's shaft climb (its highest save by heights.py, after idling SETTLE steps),
next to states from a route that got through (trace_route.py dumps), in one strip:
runs/autopsy_shaft/tops.png.
Usage: python checks/autopsy_shaft/shots.py <snapshot or state file> ...
"""
import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

from controls import FRAMES_PER_STEP
from emulator import Emulator
from explorers import ROM
from metroid import energy_of

SETTLE = 60

if __name__ == "__main__":
    import checkpoints
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    pictures = []
    for source in sys.argv[1:]:
        if source.endswith(".state"):
            state, label = open(source, "rb").read(), os.path.basename(source).removesuffix(".state")
        else:
            top = next(r for r in map(json.loads, open(f"runs/autopsy_shaft/{source.replace('/', '_')}.heights.jsonl")) if r["alive"])
            state = checkpoints.open_saves(source).state(top["i"])
            label = f"{source.split('/')[-1]} top {top['settled']}"
        emulator.load(state)
        energy = energy_of(emulator.memory())
        emulator.run(0, FRAMES_PER_STEP * SETTLE)
        picture = Image.fromarray(np.asarray(emulator.screenshot(), np.uint8)).resize((256 * 2, 240 * 2), Image.NEAREST)
        ImageDraw.Draw(picture).text((8, 8), f"{label} energy {energy}", fill=(255, 255, 0))
        pictures.append(picture)
    strip = Image.new("RGB", (sum(p.width for p in pictures), pictures[0].height))
    for k, p in enumerate(pictures):
        strip.paste(p, (k * p.width, 0))
    strip.save("runs/autopsy_shaft/tops.png")
    print("runs/autopsy_shaft/tops.png")
