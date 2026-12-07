"""
Replays a save's route from its run's start state, each try (parent link) tracked the way explorers.explore tracks it:
from the parent's stored camera, moved() per step, the idle-START respawn window. Checks every link's end against the
stored camera, and prints the steps of the chosen links where the game mode, a room load, the respawn window or the
map position changes (labels from metroid.py: grading only).
Also keeps every look (looks.screen_look, as explorers takes it) seen at a settled step, first sighting wins, as
look -> camera minus scroll (an anchor, as loop closure keeps them), and when a respawn window ends says whether its
landing look was seen before and where that would put the camera: the check for "place a respawn by its look".
--loads keeps looks the way explorers' loop closure does (only as the camera settles after a room load; a look seen
again more than a screen away is ambiguous for good) instead of at every settled step.
--still keeps looks the proposed way: once per stop, when the camera has not moved for GAME.settle_steps steps.
--fix tries the first proposed fix (superseded: see teleport_sim.py's lost rule, now explorers.recognise): a respawn whose landing look was seen before puts the camera there, and each try starts
from the previous try's replayed camera (not the stored one), so the fix carries down the chain.
Usage: python checks/copies/replay.py <run id> <row> [child row of a link to trace ...] [--loads|--still] [--fix] [--database file]
"""
import json
import os
import sqlite3
import sys
from pathlib import Path

from controls import FRAMES_PER_STEP, actions
from emulator import Emulator
from explorers import GAME, ROM, moved, room_load, scroll_block, Settings

RESPAWN_STEPS = 200  # gen9's respawn window (12de7a7): this replays gen9's tracking
from looks import screen_look
from places import SCREEN
from metroid import GAME_MODE, MAP_X, MAP_Y, area_of


def label(memory):
    return int(memory[GAME_MODE]), area_of(memory), int(memory[MAP_Y]), int(memory[MAP_X])


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    database = sys.argv[sys.argv.index("--database") + 1] if "--database" in sys.argv else "runs/explorer.sqlite"
    if "--database" in sys.argv:
        args.remove(database)
    loads_only, still_only, fix = "--loads" in sys.argv, "--still" in sys.argv, "--fix" in sys.argv
    run, row, traced = int(args[0]), int(args[1]), {int(a) for a in args[2:]}
    db = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    settings_json = json.loads(db.execute("SELECT settings FROM runs WHERE id = ?", (run,)).fetchone()[0])
    chain = []
    while row is not None:
        row_, parent, route_from, tail, x, y = db.execute(
            "SELECT row, parent, route_from, tail, x, y FROM saves WHERE run = ? AND row = ?", (run, row)).fetchone()
        assert route_from == parent, f"row {row_}: route_from {route_from} is not parent {parent}"
        chain.append((row_, bytes(tail or b""), (x, y)))
        row = parent if parent != row_ else None
    chain.reverse()
    config = json.loads(Path("runs/gen9/c03/config.json").read_text()) if run == 44 else {}
    settings = Settings(**{k: v for k, v in config.items() if k in Settings.__dataclass_fields__})
    block = scroll_block(settings)
    buttons = actions(True)
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    emulator.load(Path(settings_json.get("start_state", "cache/power-on.state")).read_bytes())
    carried, moved_by_fix, stops = None, 0, 0
    anchors = {}  # look -> (camera - scroll, row of the link, step)
    for (parent_row, _, start), (child_row, tail, stored) in zip(chain, chain[1:]):
        trace = child_row in traced
        state = emulator.save()
        previous_scroll = emulator.scroll(state)
        position = previous_scroll if start[0] is None else (carried if fix and carried is not None else start)
        respawning = settled = still = 0
        last = None
        if trace:
            print(f"link {parent_row} -> {child_row}: {len(tail)} steps from camera {start}, scroll {previous_scroll}")
        for step, press in enumerate(tail):
            if press == len(buttons) - 1:
                respawning = RESPAWN_STEPS
            emulator.run(buttons[press], FRAMES_PER_STEP)
            state = emulator.save()
            scroll, memory = emulator.scroll(state), emulator.memory(state)
            jump = room_load(previous_scroll, scroll)
            ended = False
            if respawning:
                move = tuple(s - p for s, p in zip(scroll, previous_scroll))
                ended = any(move) and not jump
                respawning = 0 if ended else respawning - 1
                position = tuple(scroll)
            else:
                position = moved(position, previous_scroll, scroll, block)
            settled = 0 if jump else settled + 1
            still = still + 1 if scroll == previous_scroll else 0
            look = screen_look(emulator.nametable(state), scroll)
            here = tuple(p - s for p, s in zip(position, scroll))
            if ended:
                seen = anchors.get(look)
                snapped = seen and tuple(o + s for o, s in zip(seen[0], scroll))
                if fix and seen:
                    position = snapped
                print(f"  link {parent_row} -> {child_row} step {step}: respawn ends at {label(memory)}, camera {position}; "
                      f"landing look {'first seen at link ' + str(seen[1]) + ' step ' + str(seen[2]) + ' -> camera ' + str(snapped) if seen else 'never seen before'}")
            if loads_only:
                # explorers' loop-closure rule: a look counts once the camera settles after a room load; seen again
                # more than a screen away, it is ambiguous (None) for good
                if settled == GAME.settle_steps and not respawning:
                    if look not in anchors:
                        anchors[look] = (here, child_row, step)
                    elif anchors[look] and any(abs(o - h) > SCREEN for o, h in zip(anchors[look][0], here)):
                        anchors[look] = None
            elif still_only:
                # the proposed explorers rule: a look is noted once per stop, as the camera has been still GAME.settle_steps
                if still == GAME.settle_steps and not respawning:
                    stops += 1
                    if look not in anchors:
                        anchors[look] = (here, child_row, step)
                    elif anchors[look] and any(abs(o - h) > SCREEN for o, h in zip(anchors[look][0], here)):
                        anchors[look] = None
            elif settled >= GAME.settle_steps and not respawning and look not in anchors:
                anchors[look] = (here, child_row, step)
            now = (label(memory), jump, respawning > 0)
            if trace and (now != last or step == len(tail) - 1):
                print(f"  step {step:4} press {press:2} mode/area/map {now[0]} scroll {scroll} jump {jump} "
                      f"respawning {respawning} camera {position}")
            last = now
            previous_scroll = scroll
        carried = position
        moved_by_fix = moved_by_fix + (position != stored)
        if position != stored and not fix:
            print(f"  link {parent_row} -> {child_row}: replayed camera {position} != stored {stored}")
    print(f"end: camera {position} (stored {chain[-1][2]}) at {label(emulator.memory(emulator.save()))}; "
          f"{moved_by_fix} links end off their stored camera")
    print(f"replayed {len(chain) - 1} links, {sum(len(t) for _, t, _ in chain)} steps; {len(anchors)} looks kept, {stops} stops")
