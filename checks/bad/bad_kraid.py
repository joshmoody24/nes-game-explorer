"""Does filter A (repeated change while standing still, after a settle window) keep Kraid's HP byte? Kraid-room saves
of the labeled full run (grading labels only pick the saves)."""
import zlib
import numpy as np
from checks.bad_common import emulator
from checks.bad_clutter import still_changes, is_clutter, KRAID_HP

if __name__ == "__main__":
    d = np.load("cache/fullrun-labeled/labels.npz")
    keys = ["map_y", "map_x", "kraid", "game_mode", "offsets", "lengths", "is_record"]
    lab = {k: d[k] for k in keys}
    rows = np.flatnonzero((lab["map_y"] == 29) & (lab["map_x"] == 8) & (lab["kraid"] == 0) & (lab["game_mode"] == 3))
    emu = emulator()
    blob = open("cache/fullrun-labeled/states.bin", "rb")
    def state(r):
        blob.seek(int(lab["offsets"][r]))
        return zlib.decompress(blob.read(int(lab["lengths"][r])))
    hp = {int(r): int(emu.memory(state(r))[KRAID_HP]) for r in rows}
    print(f"{len(rows)} Kraid-room saves (Kraid alive, playing); HP spread {np.percentile(list(hp.values()), [0, 10, 50, 90, 100])}")
    rng = np.random.default_rng(0)
    for name, pool in [("lowest HP", sorted(hp, key=hp.get)[:12]), ("random", rng.choice(list(hp), 24, replace=False).tolist())]:
        pairs = [still_changes(emu, state(r), KRAID_HP) for r in pool]
        late = [p[0] for p in pairs]
        print(f"  {name}: HP {[hp[r] for r in pool]}\n    changes during settle {[p[1] for p in pairs]}, after settle {late}"
              f" -> {'CLUTTER (drops Kraid!)' if is_clutter(late) else 'kept'}")


def in_flight():
    """Shots fired just before the save: a twin that fires 3 steps then stands still. Where do HP drops land?"""
    from checks.bad_common import trace, FIRE, STILL, JUMP
    from checks.bad_clutter import SETTLE, WINDOW
    d = np.load("cache/fullrun-labeled/labels.npz")
    rows = np.flatnonzero((d["map_y"] == 29) & (d["map_x"] == 8) & (d["kraid"] == 0) & (d["game_mode"] == 3))
    emu = emulator()
    blob = open("cache/fullrun-labeled/states.bin", "rb")
    drops_early = drops_late = saves_hit = 0
    for r in rows[::4]:
        blob.seek(int(d["offsets"][r]))
        s = zlib.decompress(blob.read(int(d["lengths"][r])))
        for shot in ([FIRE] * 3, [JUMP + 1] * 3):
            hp = trace(emu, s, shot + [STILL] * (SETTLE + WINDOW))[:, KRAID_HP]
            drop = np.flatnonzero(np.diff(hp) < 0) + 1
            saves_hit += len(drop) > 0
            if len(drop): print(f'    row {r} shot {shot[0]}: drops at steps {drop.tolist()}, HP {hp[0]} -> {[int(hp[i]) for i in drop]}')
            drops_early += (drop < SETTLE + 3).sum()
            drops_late += (drop >= SETTLE + 3).sum()
    print(f"  in flight: {len(rows[::4])} saves x 2 shot styles, {saves_hit} hit; HP drops in the settle window {drops_early}, after it {drops_late}")


if __name__ == "__main__":
    in_flight()
