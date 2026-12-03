"""
Wall benchmark: for each wall of the winning route, explore from its start save for one 3-minute run under ONE
shared configuration, and record whether its success test holds, and how far into the archive the first success appears.
Usage: python bench.py <name> <seed> [wall ...]   (config: BENCH_ARGS env, default below; TURBO env as usual)
"""
import json, os, pickle, subprocess, sys, time, zlib
from pathlib import Path
import numpy as np

from emulator import Emulator
from explorers import ROM
from metroid import MAP_X, MAP_Y, ROOM_Y, at

MINUTES = float(os.environ.get("BENCH_MINUTES", 3.0))
MAX_FRAMES = int(float(os.environ.get("BENCH_MAX_FRAMES", 0)))  # e.g. 3e6 (about 14 hours of play); 0 = time budget only
DEFAULT_ARGS = "--keep-more 4217,263 --repeat-probability 0.99 --repeat-spread 0.09 --novel-values --workers 20"
brinstar = lambda v: (int(v[0x74]) or 0x10) == 0x10
cell = lambda v: (int(v[MAP_Y]), int(v[MAP_X]))
SHAFT = {(14, 6), (15, 6), (16, 6), (17, 6), (18, 6), (19, 6), (18, 7), (19, 7), (18, 8)}
# Each wall's history is the runs before it in the winning chain (later runs that crossed the wall would mark its
# road as worn out, which a real chain never sees). --familiar keeps only those with the same permanent progress.
HISTORY = {'kraid-fight': 'honest1,honest2,kh-honest', 'kraid-shaft': 'honest3,honest4,honest5', 'column-11': 'honest3,honest4,honest5,honest6', 'lava-corridor': 'honest3,honest4,honest5,honest6,honest8e', 'ridley-door': 'honest8e,lava-layer2c', 'ridley-fight': 'ridley-door3', 'ridley-exit': 'honest9,honest9b', 'ice-beam': 'honest10e,ice2b', 'tourian-entry': 'honest11,honest11b,honest11c', 'missile-door': 'tourian-armed3', 'zebetites': 'tourian-20m3,mb1', 'mother-brain': 'mb2,mb-cross', 'escape': '', 'first-shaft': '', 'shaft-climb': '', 'shaft-top': ''}
WALLS = {
    "kraid-fight":    ("cache/kraid-honest-farmed.state", lambda v: v[at(0x687B)] & 3),
    "kraid-shaft":    ("cache/after-kraid-brinstar.state", lambda v: brinstar(v) and cell(v) not in SHAFT and cell(v)[0] <= 14),
    "column-11":      ("cache/col11-bottom.state", lambda v: brinstar(v) and cell(v)[0] <= 7 and cell(v)[1] >= 12),
    "lava-corridor":  ("cache/lava-edge-farmed.state", lambda v: v[0x74] == 0x14),
    "ridley-door":    ("cache/ridley-door.state", lambda v: v[0x74] == 0x14 and cell(v) == (29, 17) and any(v[0x040F + 16 * k] & 0x40 and v[at(0x6AF4) + 16 * k] for k in range(6))),
    "ridley-fight":   ("cache/ratchet-2.state", lambda v: v[at(0x687C)] & 3),
    "ridley-exit":    ("cache/ridley-exit.state", lambda v: v[0x74] == 0x11),
    "ice-beam":       ("cache/col18-door.state", lambda v: v[at(0x6878)] & 0x80),
    "tourian-entry":  ("cache/col11-top.state", lambda v: v[0x74] == 0x13),
    "missile-door":   ("cache/tourian-20m.state", lambda v: v[0x74] == 0x13 and cell(v)[0] >= 8 and cell(v)[1] == 10),
    "zebetites":      ("cache/mb-rich2.state", lambda v: int(v[0x98]) >= 1),
    "mother-brain":   ("cache/mb-rich3.state", lambda v: int(v[0x98]) == 6),
    "escape":         ("cache/escape-honest.state", lambda v: v[at(0x6883)]),
    # From the game's start: through the first corridor's door into the first shaft (map column 11). Not a wall a
    # hand-place chain picked, so it doesn't favor either kind of place.
    "first-shaft":    ("cache/power-on.state", lambda v: int(v[MAP_X]) == 11),
    # Skill walls from saves the full-game chains really reached (Nov 29-30), where they stalled without hand steps:
    # carry missiles back up to the Long Beam's red door; fight Kraid from an arrival at 40 energy; finish Ridley
    # from 112 HP with 50 energy. See PROGRESS for how far a run got when it didn't break one.
    "long-beam":      ("cache/start-first-missiles.state", lambda v: int(v[at(0x6878)]) & 0x04),
    "kraid-kill":     ("cache/chain-kraid-room.state", lambda v: v[at(0x687B)] & 3),
    # Kraid from the full run ac-m11's richest save beside his room (142 energy, 10 missiles): a real arrival.
    "kraid-arrival":  ("cache/m11-rich-29-10.state", lambda v: v[at(0x687B)] & 3),
    # The same arrival edited to 2 full tanks + 99 and 15/15 missiles (diagnostic: does the fight need more resources?).
    "kraid-full":     ("cache/m11-rich-full.state", lambda v: v[at(0x687B)] & 3),
    "ridley-kill":    ("cache/chain-ridley-low.state", lambda v: v[at(0x687C)] & 3),
    # The Morph Ball, from power-on: a minute or two of exploring (run.py's end-to-end test).
    "morph-ball":     ("cache/power-on.state", lambda v: v[at(0x6878)] & 0x10),
    # Into Kraid's room, from a Ridley-killer at his door (scout run travel60, Dec 2).
    "kraid-room":     ("cache/scout-kraid-door.state", lambda v: v[0x74] == 0x12 and cell(v) == (29, 8)),
    # Both bosses beaten in one save: from a Ridley-killer at Kraid's door (scout run travel60, Dec 2).
    "both-bosses":    ("cache/scout-kraid-door.state", lambda v: v[at(0x687B)] & 3 and v[at(0x687C)] & 3),
    # Up the first shaft (column 11) from row 13 to row 12: generic places stalled here from power-on (Dec 3).
    "shaft-climb":    ("cache/shaft-r13.state", lambda v: brinstar(v) and cell(v)[1] == 11 and cell(v)[0] <= 12),
    # The same climb from the hand run's highest save still in row 13: just the crossing, cheap to test.
    "shaft-top":      ("cache/shaft-top13.state", lambda v: brinstar(v) and cell(v)[1] == 11 and cell(v)[0] <= 12),
    # Standing armed (10 missiles, 99 energy) in the room beside the Long Beam's red door, from the Nov 30 run ac-m4.
    "long-beam-door": ("cache/door-armed.state", lambda v: int(v[at(0x6878)]) & 0x04),
}
BOSS_HP, BOSS_FLAG = 0x040B, 0x040F  # enemy slot 0's health and mini-boss flag (bit 6): diagnostic only


def boss_damage(start_hp):
    """A fight's progress: health taken off the boss (all of it once he's gone) over the run's saves."""
    def progress(views, test):
        if any(test(v) for v in views):
            return start_hp
        present = [int(v[BOSS_HP]) for v in views if int(v[BOSS_FLAG]) & 0x40]
        return start_hp - min(present) if present else 0
    return progress


def climb(start):
    """A shaft climb's progress: the most pixels any save got above the start save (map row * 240 + on-screen y), in
    column 11. Measured from the start state itself: the archive's first live save needn't be it (it can be retired)."""
    height = lambda v: int(v[MAP_Y]) * 240 + int(v[ROOM_Y])
    begin = []

    def progress(views, test):
        if not begin:
            begin.append(height(Emulator(os.environ["QUICKNES_CORE"], ROM).view(Path(start).read_bytes())))
        heights = [height(v) for v in views if brinstar(v) and int(v[MAP_X]) == 11]
        return max(0, begin[0] - min(heights)) if heights else 0
    return progress


PROGRESS = {"shaft-climb": climb("cache/shaft-r13.state"), "shaft-top": climb("cache/shaft-top13.state"), "kraid-kill": boss_damage(96), "kraid-arrival": boss_damage(96), "kraid-full": boss_damage(96), "ridley-kill": boss_damage(112),  # other walls: map cells reached
            "long-beam-door": lambda views, test: 100 * any(test(v) for v in views)}  # passing is the whole point here

if __name__ == "__main__":
    name, seed = sys.argv[1], sys.argv[2]
    walls = sys.argv[3:] or list(WALLS)
    args = os.environ.get("BENCH_ARGS", DEFAULT_ARGS).split()
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    results = {}
    for wall in walls:
        start, test = WALLS[wall]
        run = f"bench/{name}/s{seed}/{wall}"
        familiar = ["--familiar", HISTORY[wall]] if HISTORY[wall] and os.environ.get("BENCH_HISTORY", "1") == "1" else []
        began = time.time()
        subprocess.run(["python", "-u", "go_explore.py", run, "--minutes", str(MINUTES), "--seed", str(seed), "--start-state", start, "--stop-when", wall, "--max-frames", str(MAX_FRAMES)] + args + familiar,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not (Path("runs") / run / "checkpoint.pkl.z").exists():
            print(f"{name} seed {seed} {wall}: crashed (no checkpoint; e.g. killed at the memory cap)", flush=True)
            continue
        states = pickle.loads(zlib.decompress((Path("runs") / run / "checkpoint.pkl.z").read_bytes()))["states"]
        first = next((i for i, s in enumerate(states) if test(emulator.view(s))), None)
        frames = int(np.load(Path("runs") / run / "segments.npz")["frames"].sum())
        results[wall] = None if first is None else {"seconds": round(time.time() - began), "frames": frames, "play hours": round(frames / 60 / 3600, 2)}
        print(f"{name} seed {seed} {wall}: " + ("not broken" if first is None else f"broken in {results[wall]['seconds']}s, {results[wall]['frames'] / 1e6:.1f}M frames = {results[wall]['play hours']} hours of play"), flush=True)
    out = Path("runs/bench") / name / f"s{seed}.json"; out.write_text(json.dumps(results))
    print(name, seed, "broke", sum(1 for v in results.values() if v), "of", len(results), "walls")
