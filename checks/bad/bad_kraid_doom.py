"""Kraid-room saves of the labeled full run (labels only pick them): how many fail 'answers to input after standing
still 60 steps'? Split by Kraid's HP, so we see if the fight's best saves would be dropped."""
import zlib
import numpy as np
from checks.bad_common import emulator
from checks.bad_deaf import deaf, later
from checks.bad_clutter import KRAID_HP
import metroid

if __name__ == "__main__":
    d = np.load("cache/fullrun-labeled/labels.npz")
    rows = np.flatnonzero((d["map_y"] == 29) & (d["map_x"] == 8) & (d["kraid"] == 0) & (d["game_mode"] == 3))
    emu = emulator()
    blob = open("cache/fullrun-labeled/states.bin", "rb")
    out = {"hurt (HP < 96)": [], "full HP": []}
    energy = {k: [] for k in out}
    for r in rows:
        blob.seek(int(d["offsets"][r]))
        s = zlib.decompress(blob.read(int(d["lengths"][r])))
        m = emu.memory(s)
        k = "hurt (HP < 96)" if m[KRAID_HP] < 96 else "full HP"
        out[k].append(deaf(emu, s) or deaf(emu, later(emu, s)[0]))
        energy[k].append(metroid.energy_of(m) + 100 * int(d["energy_tanks"][r]) if "energy_tanks" in d.files else metroid.energy_of(m))
    hp = []
    for r in rows:
        blob.seek(int(d["offsets"][r])); s = zlib.decompress(blob.read(int(d["lengths"][r])))
        hp.append((int(emu.memory(s)[KRAID_HP]), "deaf now" if deaf(emu, s) else "doomed" if deaf(emu, later(emu, s)[0]) else "ok"))
    hp.sort()
    print("  12 lowest Kraid HP (HP, fails rule):", hp[:12], " deaf now among HP<96:", sum(h < 96 and k == "deaf now" for h, k in hp))
    for k, v in out.items():
        print(f"  Kraid room, {k}: {len(v)} saves, fail the rule {np.mean(v):.0%}")
