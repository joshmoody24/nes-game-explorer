"""
Numbers that may only get better: short runs of each game from power-on (SEEDS), and what they cost or got wrong.
ratchets.json holds each number's best (its mean over the seeds) and its wobble: how far the seeds lay apart when it was
first held, since any change reshuffles the tries.

    tools/dev python ratchets.py [game ...]          measures (3 runs a game, one core and a few minutes each) and compares; exit 1 if any is worse
    tools/dev python ratchets.py [game ...] --hold   the same, then holds every better number, and every one not held yet

These are for what every change could quietly spoil. Whether a change plays better is a race's job (suite.py).
"""
import argparse
import json
import os
import resource
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
HELD = HERE / "ratchets.json"
GAMES = ("metroid", "zelda", "smb")
SEEDS = (3, 4, 5)
TRIES = 20_000  # about 6M frames: past the first screens and several relearnings, 3 to 5 minutes on one core
APART = 16  # px: a tracked position off by less is the same spot
SHUNNED = 0.1  # of even odds: a button pressed less than this is as good as lost


def misfiled(rooms, local, tracked, places):
    """(the share of saves in false copies, the share in places two rooms share): rooms, where each save really is; local,
    its (x, y) there; tracked, the (x, y) the explorer gives it; places, where it is filed. A room that is on the map once
    has one distance between the two; saves at any other are copies."""
    shift, usual = np.asarray(tracked) - np.asarray(local), {}
    by_room, by_place = defaultdict(list), defaultdict(Counter)
    for k, (room, place) in enumerate(zip(rooms, places)):
        by_room[room].append(k)
        by_place[place][room] += 1
    for room, saves in by_room.items():
        usual[room] = np.array(Counter(map(tuple, (shift[saves] // APART).tolist())).most_common(1)[0][0]) * APART + APART / 2
    copies = np.mean([np.abs(shift[k] - usual[room]).max() > APART * 1.5 for k, room in enumerate(rooms)])
    merged = sum(sum(found.values()) - max(found.values()) for found in by_place.values()) / len(rooms)
    return float(copies), float(merged)


def shunning(styles, buttons):
    """The share of button odds (styles) under which some button gets less than SHUNNED of its even share. buttons: for
    each button, which actions press it."""
    from explorers import odds_of, style_values
    odds = np.array([odds_of(style_values(style)) for style in styles])
    return float(np.mean([(odds[:, presses].sum(1) < SHUNNED * presses.mean()) for presses in buttons], axis=0).astype(bool).mean())


def measured(game, seed):
    """The game's numbers at one seed, in a process of its own: the explorer's modules read their game once."""
    said = subprocess.run([sys.executable, "-P", __file__, "--one", game, "--seed", str(seed)], cwd=HERE, capture_output=True, text=True,
                          env=os.environ | {"EXPLORER_GAME": game, "PYTHONPATH": str(HERE), "PYTHONHASHSEED": "0", "SQLITE_TMPDIR": "/dev/shm"})
    if said.returncode:
        raise SystemExit(f"{game}: {said.stderr.strip()[-2000:]}")
    return json.loads(said.stdout.splitlines()[-1])


def measure_one(game, seed):
    import importlib

    import facts
    import states
    from controls import TURBO, actions, pickable
    from emulator import Emulator, button_mask
    where = importlib.import_module(f"{game}.cases").where
    with tempfile.TemporaryDirectory(prefix="ratchet-", dir="/dev/shm") as folder:
        (Path(folder) / "roms").symlink_to(HERE / "roms")
        subprocess.run([sys.executable, "-P", str(HERE / "go_explore.py"), "ratchet", "--workers", "1", "--seed", str(seed), "--segments", str(TRIES), "--minutes", "60",
                        "--facts", f"{folder}/facts.sqlite"], cwd=folder, check=True, stdout=subprocess.DEVNULL)
        used = resource.getrusage(resource.RUSAGE_CHILDREN)
        connection = facts.reader(f"{folder}/facts.sqlite")
        states.use(connection)
        emulator = Emulator(os.environ["QUICKNES_CORE"], f"{HERE}/roms/{game}.nes")
        memories = {row: emulator.memory(states.unpack(state)).copy() for row, state in connection.execute("SELECT row, state FROM states WHERE run = 1")}
        frames = facts.frames_so_far(connection, 1)
        facts.unpacked(connection, 1, "saves", ("row", "place", "player_x", "player_y", "style"))
        saves = [save for save in connection.execute("SELECT row, place, player_x, player_y, style FROM saves WHERE run = 1 AND player_x IS NOT NULL")
                 if save[0] in memories]
        standing = [(place, x, y, there) for row, place, x, y, _ in saves if (there := where(memories[row]))]
        copies, merged = misfiled([there[0] for *_, there in standing], [there[1:] for *_, there in standing], [(x, y) for _, x, y, _ in standing],
                                  [place for place, *_ in standing])
        pressed = np.array(actions(True)[:pickable(actions(True))]) & ~TURBO
        buttons = [(pressed & button_mask(name)) > 0 for name in ("LEFT", "RIGHT", "UP", "DOWN", "A", "B", "SELECT")]
        made = facts.next_key(connection, 1, "saves")
        return {"CPU seconds per million frames": round((used.ru_utime + used.ru_stime) / (frames / 1e6), 2),
                "false copies": round(copies, 4), "two rooms in one place": round(merged, 4),
                "saves with a lost button": round(shunning([style for *_, style in saves if style is not None], buttons), 4),
                "(live saves)": len(memories), "(saves made)": made, "(frames)": frames, "(saves placed)": len(standing)}


def together(runs):
    """({number: its mean over the runs}, {number: how far they lie apart})."""
    return ({name: round(float(np.mean([run[name] for run in runs])), 4) for name in runs[0]},
            {name: round(max(run[name] for run in runs) - min(run[name] for run in runs), 4) for name in runs[0]})


def compared(found, held):
    """[(game, number, now, its best or None, whether worse than its wobble allows)]."""
    out = []
    for game, numbers in found.items():
        for name, now in numbers.items():
            if name.startswith("("):  # for the reader, not held
                continue
            best = held.get(game, {}).get(name)
            out.append((game, name, now, best and best["best"], best is not None and now > best["best"] + best["wobble"]))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("games", nargs="*", default=GAMES)
    parser.add_argument("--hold", action="store_true")
    parser.add_argument("--one", help=argparse.SUPPRESS)
    parser.add_argument("--seed", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.one:
        print(json.dumps(measure_one(args.one, args.seed)))
        return
    held = json.loads(HELD.read_text()) if HELD.exists() else {}
    jobs = [(game, seed) for game in args.games for seed in SEEDS]
    with ThreadPoolExecutor(len(jobs)) as pool:
        runs = dict(zip(jobs, pool.map(lambda job: measured(*job), jobs)))
    seeds = {game: together([runs[game, seed] for seed in SEEDS]) for game in args.games}
    found = {game: means for game, (means, _) in seeds.items()}
    rows = compared(found, held)
    for game, name, now, best, worse in rows:
        print(f"{game:8} {name:32} {now:<8} best {'none held' if best is None else best}{'  WORSE' if worse else ''}")
    for game, numbers in found.items():
        print(f"{game:8} " + ", ".join(f"{name[1:-1]} {now:,}" for name, now in numbers.items() if name.startswith("(")))
    if args.hold:
        for game, name, now, best, _ in rows:
            if best is None:
                held.setdefault(game, {})[name] = {"best": now, "wobble": seeds[game][1][name]}
            elif now < best:
                held[game][name]["best"] = now
        HELD.write_text(json.dumps(held, indent=1) + "\n")
    sys.exit(any(worse for *_, worse in rows))


if __name__ == "__main__":
    main()
