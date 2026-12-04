"""
A truth for the merge study: every live save's camera position replayed from the run's start state over the whole route
tree (each route node once, from its parent node's end state), tracked without the explorer's two known losses:
- a camera move up to TRUE_CUT px a step counts in full (falls scroll 18 px a 4-frame step; the explorer's CUT is 16);
- after a game over, the position restarts from the scroll when play resumes (not when START is pressed).
Metroid's game mode is read for the second rule: this is a grading tool, not explorer code. Check: every save in the
start corridor (map row 14) should land on one camera y.
Writes runs/merge/<run>.truth.json: {save index: [x, y]}.
Usage: [TRUE_CUT=px] python checks/merge/truth.py <run> [start state, default the run's config start_state or cache/power-on.state]
"""
import json
import os
import sys
import time
import zlib
from collections import Counter
from pathlib import Path

from checks.merge.common import emulator, in_corridor, label, load
from controls import FRAMES_PER_STEP, actions
from explorers import CUT, SCROLL_RANGE
from metroid import GAME_MODE, GAME_OVER, PLAYING
from routes import ROOT, Routes

TRUE_CUT = int(os.environ.get("TRUE_CUT", 64))


FAST = Counter()  # (axis, move) for counted moves over the explorer's CUT


def track(position, previous_scroll, scroll):
    def step(axis, p, q, s, r):
        move = (s - q + r // 2) % r - r // 2
        if CUT < abs(move) <= TRUE_CUT:
            FAST[axis, move] += 1
        return p + (move if abs(move) <= TRUE_CUT else (move + 8) % 16 - 8)
    return tuple(step(axis, p, q, s, r) for axis, p, q, s, r in zip("xy", position, previous_scroll, scroll, SCROLL_RANGE))


if __name__ == "__main__":
    run = sys.argv[1]
    data, live = load(run)
    config = json.loads((Path("runs") / run / "config.json").read_text())
    start_path = sys.argv[2] if len(sys.argv) > 2 else config.get("start_state") or "cache/power-on.state"
    routes, paths = Routes.from_data(data), data["paths"]
    wanted = {}
    for i in live:
        if paths[i] is not None and paths[i] != ROOT:
            wanted.setdefault(paths[i], []).append(i)
    needed = set()
    for node in wanted:
        while node != ROOT and node not in needed:
            needed.add(node)
            node = routes.parent[node]
    order = sorted(needed)
    pending = Counter(routes.parent[n] for n in order)
    total = sum(len(routes.tail[n]) for n in order)
    print(f"{run}: {len(wanted)} route ends for {sum(map(len, wanted.values()))} live saves; {len(order)} nodes, {total} steps")
    buttons = actions(True)
    emu = emulator()
    emu.load(Path(start_path).read_bytes())
    start = emu.save()
    s0 = emu.scroll(start)
    ends = {ROOT: (bytes(start), s0, s0, False)}  # node -> (end state, tracked camera, scroll, game over seen)
    truth, done, clock = {}, 0, time.time()
    for n in order:
        parent = routes.parent[n]
        state, position, previous_scroll, over = ends[parent]
        pending[parent] -= 1
        if not pending[parent] and parent != ROOT:
            del ends[parent]
        emu.load(state)
        for press in routes.tail[n]:
            emu.run(buttons[press], FRAMES_PER_STEP)
            s = emu.save()
            scroll = emu.scroll(s)
            mode = emu.view(s)[GAME_MODE]
            if mode == GAME_OVER:
                over = True
            if over and mode == PLAYING:
                position, over = scroll, False
            else:
                position = track(position, previous_scroll, scroll)
            previous_scroll = scroll
        done += len(routes.tail[n])
        for i in wanted.get(n, []):
            truth[i] = position
        if pending[n]:
            ends[n] = (bytes(emu.save()), position, previous_scroll, over)
        if time.time() - clock > 30:
            clock = time.time()
            print(f"  {done}/{total} steps, {len(ends)} states held")
    out = Path("runs/merge") / (run.replace("/", "_") + (".truth.json" if TRUE_CUT == 64 else f".truth-cut{TRUE_CUT}.json"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({i: list(p) for i, p in truth.items()}))
    corridor_y = Counter()
    for i in truth:
        if in_corridor(label(emu.memory(zlib.decompress(data["states"][i])))):
            corridor_y[truth[i][1]] += 1
    print(f"corridor saves by true camera y: {corridor_y.most_common(10)}")
    print(f"steps whose camera move is over the explorer's CUT ({CUT}) and counted here: {sum(FAST.values())} of {done}: "
          f"{sorted(FAST.items(), key=lambda kv: -kv[1])[:12]}")
