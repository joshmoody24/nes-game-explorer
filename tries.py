"""
Tries played by the core in Rust, in the place of explorers.worker (EXPLORER_WORKER=tries): `explorer tries` plays, and this process tells it the tasks
and hands its segments on (core/src/tries.rs is the other end). Goes when the core plays whole runs.
"""
import dataclasses
import json
import os
import queue
import subprocess
import threading

import numpy as np

import explorers
import game_position
import hoard
import nes
import signs
import skills
import translated
from controls import actions
from places import read_parts

GAME = explorers.GAME
BUTTONS = ("repeat_probability", "repeat_spread", "long_try_share", "long_try_factor")
PATIENCE = ("idle_steps", "settle_steps", "quiet_changes", "frozen_diff", "frozen_steps", "listen_every",
               "listen_steps", "long_freeze", "rise_steps", "beaten_steps", "start_every")


def rules(settings):
    """play.rs's Rules: what a run's tries go by all its life. Refuses a game the core can't describe as Python does."""
    if GAME.console is not nes or (GAME.place, GAME.holdings, GAME.copy_kind) != (nes.place, nes.holdings, nes.copy_kind) or GAME.style_mutation != 0.3:
        raise SystemExit("the core in Rust plays NES games by nes.py's places, holdings and copies, and habits that change by 0.3 (dice.rs)")
    model = game_position.read(settings.game_position)
    of_the_game = lambda names: {name: getattr(GAME, name) for name in names}
    whereabouts = of_the_game(("cut", "settle_steps")) | {
        "cell": int(nes.BLOCK * settings.place_grain), "position": model and dataclasses.asdict(model),
        "player": nes.player_indices(settings.player_bytes), "y_on_screen": bool(settings.player_y_screen), "x_scrolled": bool(settings.player_x_scrolled),
        "bosses": [{"room": boss.room[1:], "health": boss.health, "death": boss.death} for boss in settings.bosses]}
    return of_the_game(BUTTONS) | {
        "presses": actions(True), "odd_tries": settings.odd_tries, "patience": of_the_game(PATIENCE), "whereabouts": whereabouts,
        "game_over": signs.table(GAME.game_over), "milestones": [(name, signs.table(sign)) for name, sign in GAME.milestones.items()], "watched": GAME.watched}


def hoarded(hoard_list):
    proven = {k for k, _ in hoard.proven_entries(hoard_list)}
    return [{"byte": hoard.byte(entry), "mask": hoard.mask(entry), "scale": scale, "item": "&" in entry, "proven": k in proven}
            for k, (entry, scale) in enumerate(zip(hoard.entries(hoard_list), hoard.scale_list(hoard_list)))]


def known_skills(text):
    return [[(when, [skills.pressed(((None, masks),), button, None) for button in range(len(skills.PRESSES))]) for when, masks in skill] for skill in skills.read(text)]


class Core:
    """One `explorer tries`."""

    def __init__(self, settings, seeds):
        core, rom = os.environ["QUICKNES_CORE"], GAME.rom
        pieces = translated.file_of(rom, core)
        self.seconds = 0  # that its tries took, without the telling
        self._program = subprocess.Popen([os.environ["EXPLORER"], "tries"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self._tell({"core": core, "rom": os.path.realpath(rom), "pieces": str(pieces) if translated.is_whole(pieces) else None, "seeds": seeds, "rules": rules(settings)})

    def _tell(self, what, state=b""):
        self._program.stdin.write(json.dumps(what, default=int).encode() + b"\n" + state)
        self._program.stdin.flush()

    def play(self, task, draws=None):
        """The Segment a task of explorers.worker comes to. draws: a recorded try's, in place of the core's own dice."""
        start, state, length, place, position, style, snapshot, updates, hoard_list, skills_known, anchors = task
        self._tell({"start": {"place": place, "position": position, "style": None if style is None or draws else np.frombuffer(style, np.int16).tolist(), "length": length},
                    "state_size": len(state), "snapshot": snapshot, "updates": [(place, visit.holdings, visit.path_length) for place, visit in map(explorers.pickle.loads, updates)],
                    "anchors": anchors, "hoard": hoarded(hoard_list), "skills": known_skills(skills_known), "draws": draws}, state)
        line = self._program.stdout.readline()
        if not line:
            raise SystemExit(f"the core in Rust ended with {self._program.wait()}")
        return self._segment(json.loads(line), start, hoard_list)

    def _segment(self, told, start, hoard_list):
        read, size = self._program.stdout.read, told["state_size"]
        self.seconds += told["seconds"]
        presses, watched, last = read(told["presses"]), read(told["watched"]), read(size)
        finds = [((read_parts(place), 0), (read(size), find["length"], tuple(find["held"]), tuple(find["position"]), find["look"])) for place, kept in told["finds"] for find in kept]
        ranges = {}
        for row in np.frombuffer(watched, np.uint8).reshape(-1, len(GAME.watched)).tolist() if GAME.watched else ():
            ranges = explorers.watching(ranges, GAME.watch(dict(zip(GAME.watched, row))))
        origin = lambda point: point and tuple(point)
        return explorers.Segment(
            start, finds, told["frames"], told["gaps"], presses, told["died"], np.array(told["style"], np.int16).tobytes(), hoard_list,
            anchors={look: origin(point) for look, point in told["anchors"]}, respawned_at=told["respawned_at"], acquired=[tuple(risen) for risen in told["acquired"]],
            watched={name: (low, high) for name, (low, high) in ranges.items() if low != high}, in_play=told["in_play"],
            milestones={one["name"]: (one["step"], read(size), one["held"], last if one["lasted"] else None) for one in told["milestones"]})


def worker(connection, settings, seed, index):
    """explorers.worker."""
    core, tasks = Core(settings, [seed, index]), queue.SimpleQueue()

    def read_tasks():  # explorers.worker says why a thread, and why the main process gone ends it
        try:
            while (task := connection.recv()) is not None:
                tasks.put(task)
        except (EOFError, OSError):
            pass
        tasks.put(None)
    threading.Thread(target=read_tasks, daemon=True).start()
    while (task := tasks.get()) is not None:
        connection.send(core.play(task))
