"""
Filter A: a record measure (room, byte) is clutter when, while Samus stands still, the byte keeps changing (2+ times)
after a settle window that lets any shot already in flight land, at most of several saves (half the measure's own
record saves, half other saves in the room). Share of record tries it would drop; Kraid's health must survive.
Usage: python -m checks.bad_clutter <run> [<run> ...]   (VERBOSE=1 lists measures)
"""
import collections, os, sys
import numpy as np
import checkpoints
from controls import ACTIONS, FRAMES_PER_STEP
from places import is_record, room_of
from checks.bad_common import emulator, trace, STILL, FIRE, JUMP, LEFT, RIGHT

SETTLE, WINDOW, SAVES, TOP = 30, 130, 6, 80
KRAID_HP = 0x40B
VERBOSE = os.environ.get("VERBOSE")


def still_changes(emu, state, byte):
    rows = trace(emu, state, [STILL] * (SETTLE + WINDOW))[:, byte]
    return int((np.diff(rows[SETTLE:]) != 0).sum()), int((np.diff(rows[:SETTLE + 1]) != 0).sum())


def is_clutter(late):
    return sum(c >= 2 for c in late) > len(late) / 2


def archive(emu, run, rng):
    saves = checkpoints.open_saves(run)
    live = saves.live()
    by_room, by_measure = collections.defaultdict(list), collections.defaultdict(list)
    tried = collections.Counter()
    for i in live:
        p = saves.places[i]
        if p is None:
            continue
        by_room[room_of(p)].append(i)
        if is_record(p):
            tried[(room_of(p), p[2])] += saves.times_chosen[i]
            by_measure[(room_of(p), p[2])].append(i)
    total = sum(tried.values())
    all_tries = sum(saves.times_chosen[i] for i in live)
    print(f"{run}: {len(tried)} record measures, record tries {total} of {all_tries} ({total / max(all_tries, 1):.0%})")
    verdict = collections.Counter()
    for m, n in tried.most_common(TOP):
        own = rng.choice(by_measure[m], min(SAVES // 2, len(by_measure[m])), replace=False).tolist()
        other = rng.choice(by_room[m[0]], min(SAVES - len(own), len(by_room[m[0]])), replace=False).tolist()
        pairs = [still_changes(emu, saves.state(i), m[1]) for i in own + other]
        late = [p[0] for p in pairs]
        kind = "clutter" if is_clutter(late) else "settled-only" if any(p[1] for p in pairs) else "kept"
        verdict[kind] += n
        if VERBOSE:
            print(f"    {m[0]} byte {m[1]} ({hex(m[1])}): {n} tries; changes after settle {late}, during settle {[p[1] for p in pairs]} -> {kind}")
    covered = sum(verdict.values())
    print(f"  top {TOP} measures cover {covered / max(total, 1):.0%} of record tries. Of those tries: "
          + ", ".join(f"{k} {v / covered:.0%}" for k, v in verdict.items())
          + f". Clutter = {verdict['clutter'] / max(all_tries, 1):.1%} of all tries (top measures only)")


def kraid(emu, rng):
    """Fight states from start-kraid just before HP drops (a shot in flight): does the filter keep the HP byte?"""
    base = open("cache/start-kraid.state", "rb").read()
    print(f"kraid: start HP {emu.memory(base)[KRAID_HP]}")
    before_hit, hits = [], 0
    for k in range(60):
        emu.load(base)
        history = []
        for _ in range(300):
            a = int(rng.choice([FIRE, FIRE, FIRE, JUMP + 1, LEFT + 2, RIGHT + 2, LEFT, RIGHT, STILL]))
            history.append(emu.save())
            hp = emu.memory()[KRAID_HP]
            emu.run(ACTIONS[a], FRAMES_PER_STEP)
            if emu.memory()[KRAID_HP] < hp and 0 < hp <= 96:
                hits += 1
                if len(history) > 3:
                    before_hit.append(history[-3])
        if len(before_hit) >= 12:
            break
    print(f"  {hits} hits in {k + 1} rollouts; testing {len(before_hit[:12])} saves taken 2 steps before a hit")
    pairs = [still_changes(emu, s, KRAID_HP) for s in before_hit[:12]]
    late = [p[0] for p in pairs]
    print(f"  HP changes standing still: during settle {[p[1] for p in pairs]}, after settle {late} -> "
          f"{'CLUTTER (filter would drop Kraid!)' if is_clutter(late) else 'kept'}")


if __name__ == "__main__":
    emu = emulator()
    rng = np.random.default_rng(0)
    kraid(emu, rng)
    for run in sys.argv[1:]:
        archive(emu, run, rng)
