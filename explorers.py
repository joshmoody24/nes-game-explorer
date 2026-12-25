"""
Worker processes that press random buttons from saved states, one emulator each.

Each worker knows the archive's places and the visits kept at each, so it can send back only states that are new or
better. The main process keeps an append-only log of (place, visit) updates: workers share a snapshot of it
(shared_places) and are sent what follows.
"""

import atexit
import dataclasses
import functools
from collections import deque
import cProfile
import os
import pickle
import queue
import selectors
import threading
from dataclasses import dataclass
from multiprocessing import get_context

import numpy as np

from controls import BUTTONS, CONSOLE, FRAMES_PER_STEP, actions, button_mask, pickable
from emulator import TURBO, switched_on
import hoard
import game_position
from keep import Visit, beats
from listening import Experience, ItemsInPlay, Pickups, Refills, beaten_at_end, presses_start
from nes import player_part, player_values, position_of, scroll_place
import shared_places
import skills
import workers

import game
from places import room_of


GAME = game.current()
ROM = GAME.rom


@dataclass(frozen=True)
class Settings:
    steps_per_segment: int = 50
    # Hoarding: comma-separated memory indices (memory() numbering, optionally "index:scale") of things random
    # play spends. Each place keeps every visit that no other visit beats on all of them (see keep.beats), so
    # nothing is traded for anything else; a state holding more can become one holding less, not back. Empty
    # keeps just the shortest path.
    hoard_list: str = ""  # relearned from the archive as the run goes (go_explore.relearn_keep, hoard.py)
    # memory() indices of the player's position, comma-separated; go_explore fills it in (see contingency.py).
    player_bytes: str = ""
    player_y_screen: bool = False  # the height byte is a screen y even when the x byte counts on the background (go_explore checks)
    player_x_scrolled: bool = False  # the x byte counts on the background, so screen x = x byte - scroll x (go_explore checks)
    # Places in blocks of this many BLOCKs (--place-grain; 64 px reached 15 rooms vs 42 at 16 px in 85M frames, Dec 15): R4 kept ~140 16-px places per map room and their
    # first sightings were most of its map finds; 64 px still gives ~4 steps per screen up a shaft (FINDINGS Dec 15).
    # A try starts from its save's exact position (archive.positions), so a coarser place doesn't lose dead reckoning.
    # Below 1 is finer than BLOCK: 0.5 is 8 px.
    place_grain: float = 1.0
    # The bytes in which the game itself keeps the camera's position (game_position.Model.text), for a run's whole life; empty: dead reckoning.
    # As an option also "stored" (game_position.named).
    game_position: str = ""
    odd_tries: bool = False  # half the tries drop their line's habits: half of those hold one random button, half draw at even odds; a find still inherits the line's
    learn_skills: bool = False  # what spends a proven supply is learned (learned_skills.py), and tries may press it as one button (drawn_try)
    skills: str = ""  # the skills learned so far (skills.py)
    levels: tuple = ()  # found by dreaming (weak.levels), (room, byte, marks): to a save that lacks what his death leaves, a place in that room also says how low the byte is, so that who paid for a hit isn't pushed out by who holds more
    asked: str = ""  # "x,y:thing>=least ..." (goals.Toward.asked): in that room a place also says which of them a save holds

HOARDED, ITEM = 1, 2  # the marks of bytes that explore asks its News about

FOUND_IN_PLAY = ("hoard_list", "skills", "asked", "levels", "player_bytes", "player_y_screen", "player_x_scrolled")  # Settings a run finds by itself: no options


def place_of_state(emulator, state, settings):
    """The place of a stored state with no history."""
    return scroll_place(emulator.scroll(state), settings.place_grain) + player_part(player_values(emulator.view(state), settings))


@functools.lru_cache(maxsize=4)
def levels_by_room(levels):
    """{room: (byte, marks)s} of Settings.levels."""
    found = {}
    for room, byte, marks in levels:
        found.setdefault(room, []).append((byte, marks))
    return found


def with_level(place, memory, settings):
    """place, and beside it (byte, how low it is) of the first that Settings.levels names for its room, but those whose marks memory holds all of: that boss is dead to this save. One at
    most: a place for each pair of two bosses' healths would be thousands."""
    low = next(((byte, int(memory[byte])) for byte, marks in levels_by_room(settings.levels).get(room_of(place), ())
                if any(memory[at] & bits != now for at, bits, now in marks)), None)
    return (*place, low) if low else place


def level_of(place):
    """What with_level put beside place, or None."""
    return place[-1] if isinstance(place[-1], tuple) and isinstance(place[-1][0], int) else None  # not with_needs_met's


def has(memory, things):
    """Whether memory holds things: ((hoard entry, the least amount of it), ...)."""
    return all(hoard.amount(thing, memory[hoard.byte(thing)] & hoard.mask(thing)) >= least for thing, least in things)


@functools.lru_cache(maxsize=4)
def needs_by_room(asked):
    """{room: ((thing, least), ...)} of Settings.asked."""
    needs = defaultdict(list)
    for one in asked.split():
        where, need = one.split(":")
        thing, least = need.split(">=")
        needs["room", *map(int, where.split(","))].append((thing, int(least)))
    return dict(needs)


def with_needs_met(place, memory, asked):
    """place, and which of the things asked in its room a save there holds, if any: who brings them is never beaten there by who doesn't."""
    met = tuple(f"{thing}>={least}" for thing, least in needs_by_room(asked).get(room_of(place), ()) if has(memory, [(thing, least)])) if asked else ()
    return (*place, met) if met else place


@dataclass
class Segment:
    """What one stretch of random buttons found: ((place, kind), (state, path length from the start, supplies, position,
    look)) for each visit no kept visit beats (see keep.beats), several at a place when none beats another."""
    start: int  # archive index it started from
    candidates: list
    frames: int
    gaps: list  # for each new place, steps since the previous new place (or since the segment began)
    actions: bytes  # index into controls.actions(True) for every step, so it can be replayed exactly
    died: bool = False  # ended in game over
    style: bytes = None  # the button odds (log weights, float16) this try used; what it found inherits them
    hoard_list: str = ""  # the hoarded bytes its supplies follow (the main process may have relearned since)
    anchors: dict = None  # looks first seen on this try, or found ambiguous: look -> origin (position minus scroll) or None (see recognise)
    respawned_at: int = None  # the step a respawn re-placed this try (see explore), or None
    acquired: list = None  # (byte, value): bytes that rose past this worker's highest in a freeze the game left by itself (see explore)
    watched: dict = None  # GAME.watch's values that moved during the try: {name: (lowest, highest)}, for graders only
    milestones: dict = None  # GAME.milestones this try turned true: {name: (step, state then, steps held, the try's last state or None: it turned false again)}
    in_play: list = None  # item bytes this try saw change with no pickup freeze after (see explore)


def watching(ranges, values):
    """ranges ({name: (lowest, highest)}) widened to hold values (GAME.watch's)."""
    if not values:
        return ranges
    return ranges | {k: (min(v, ranges[k][0]), max(v, ranges[k][1])) if k in ranges else (v, v) for k, v in values.items()}


BEATEN = ("beaten",)  # the place of a try's last save when the game was beaten (listening.beaten): the run's goal


def style_values(style):
    """A style as floats. Stored as float16 bytes: a tuple of ~70 Python floats per save was 1.4 GB of a 1M-save archive
    (every try mutates its style, so none are shared); older checkpoints hold tuples."""
    return np.frombuffer(style, np.float16).astype(float) if isinstance(style, bytes) else np.asarray(style, float)


def odds_of(style):
    """The chance of each action under a style (its log weights), or under each of several."""
    odds = np.exp(style - style.max(-1, keepdims=True))
    return odds / odds.sum(-1, keepdims=True)


LOST = 0.1  # of a button's even share, or of the most a run ever held of something: less is as good as lost


def pressing(styles):
    """{button: for each of styles (None: even odds), whether tries by it still press the button, at least LOST of its even share}."""
    choices = np.array(actions(True)[:pickable(actions(True))]) & ~TURBO
    buttons = {name: (choices & button_mask(name)) > 0 for name in BUTTONS if name != "START"}
    still = np.ones((len(styles), len(buttons)), bool)
    at_once = 10_000  # a few MB: 474,000 at once took 620
    for begin in range(0, len(styles), at_once):
        some = styles[begin:begin + at_once]
        odds = odds_of(np.array([np.zeros(len(choices)) if style is None else np.resize(style_values(style), len(choices)) for style in some]))
        still[begin:begin + len(some)] = np.stack([odds[:, presses].sum(1) >= LOST * presses.mean() for presses in buttons.values()], 1)
    return dict(zip(buttons, still.T))


def drawn_try(rng, odds, settings):
    """(how many steps a try takes, what it presses at each, a generator that is sent the memory before it). Half of the tries press by their line's odds;
    the other half by one of the ways the settings add, each as often."""
    button = rng.choice(len(odds), p=odds)
    # Go-Explore's random exploration repeats the previous action most of the time, so it makes sustained moves (a full jump, a run across a room)
    # instead of jittering in place. Each try lowers it by a random amount up to GAME.repeat_spread, so some tries jitter: tapping a button many
    # times in a row (firing several shots) is near impossible with long holds. A share of tries runs GAME.long_try_factor times longer: pauses
    # (an item jingle, a door) can outlast a normal try, and a try that ends inside one finds nothing new, so the lineage would stop there.
    stay = GAME.repeat_probability - rng.random() * GAME.repeat_spread
    steps = settings.steps_per_segment * (GAME.long_try_factor if rng.random() < GAME.long_try_share else 1)
    others = ["even odds", "one button held"] * settings.odd_tries + ["skills"] * bool(settings.skills)
    way = rng.choice(["habits"] * len(others) + others) if others else "habits"
    if way != "habits":
        odds = np.full(len(odds), 1 / len(odds))
        button = rng.choice(len(odds))
    presses = held_and_drawn(rng, odds, button, 1 if way == "one button held" else stay, skills.read(settings.skills) if way == "skills" else ())
    next(presses)
    return steps, presses


def held_and_drawn(rng, odds, button, stay, known=()):
    """A button at each step: the last one again with chance stay, else one drawn by odds. With skills known, half of the buttons drawn carry one, which is
    pressed again and again for as long as the button is held, each time to its end."""
    drawn = lambda: known[rng.integers(len(known))] if known and rng.random() < 0.5 else None
    skill, memory = drawn(), (yield)
    while True:
        if rng.random() > stay:
            button, skill = rng.choice(len(odds), p=odds), drawn()
        for press in skills.pressed(skill, button, memory) if skill else (button,):
            memory = yield press


def told_try(buttons):
    """As drawn_try, but the try presses these buttons."""
    def presses():
        yield
        for press in buttons:
            yield press
    told = presses()
    next(told)
    return len(buttons), told


def explore(emulator, rng, settings, known, experience, start, start_state, start_path_length, start_place, start_position=None, start_style=None, anchors=None, told=None):
    """known: the archive's kept visits per place (shared_places.Known). experience: the one object all of a worker's tries share. told: what to press, instead of buttons drawn."""
    died = False
    emulator.load(start_state)
    start_memory = emulator.memory(start_state)
    pickups, items = Pickups(), ItemsInPlay()
    news = experience.begin(emulator, start_state, [{hoard.byte(e) for e in hoard.entries(settings.hoard_list)}, hoard.items_listed(settings.hoard_list)])
    refills = Refills(GAME.holdings(start_memory, settings), settings.hoard_list)
    watched = watching({}, GAME.watch(start_memory))
    unmet = {name: test for name, test in GAME.milestones.items() if not test(start_memory)}  # met already: not this try's
    holding, broken = {}, {}  # milestone -> (the step since which it holds, the state then); -> the longest it held before it turned false, as in Segment
    found, gaps = {}, []
    found_places = set()
    judged = None  # the last visit held against the known ones (keep_unless_beaten): (place, kind, holdings)
    buttons = actions(True)
    # Inherited styles: each try presses buttons with its start save's odds, mutated a little; what it finds inherits
    # them. Lineages whose style pays (e.g. rarely spending what they carry) spread by selection.
    choices = pickable(buttons)
    inherited = np.zeros(choices) if start_style is None else np.resize(style_values(start_style), choices)
    style = inherited + rng.normal(0, GAME.style_mutation, choices)
    steps, presses = drawn_try(rng, odds_of(style), settings) if told is None else told_try(told)
    stale = 0
    idle_steps = 0
    assert start_position is not None or settings.place_grain == 1, "only a BLOCK-wide place stands for an exact position (--place-grain)"
    position = start_position if start_position is not None else position_of(start_place, emulator.scroll(start_state))
    camera = game_position.followed(settings, emulator, start_state, position, anchors)
    pressed = bytearray()
    for step in range(steps):
        press = presses.send(news.memory)
        if idle_steps >= GAME.idle_steps and presses_start(idle_steps, pickups.waiting, step - pickups.frozen_since):  # see the idle check below
            press = len(buttons) - 1
            camera.lose()
            idle_steps, pickups.waiting = 0, []
        emulator.run(buttons[press], FRAMES_PER_STEP)
        pressed.append(press)
        state = emulator.save()
        memory = emulator.view(state)
        news.step(state)
        # The game is waiting (a game-over or title screen) when exactly the same bytes (its timers) change step
        # after step; in play the set keeps shifting. START is what such screens wait for, and in Metroid a game
        # over's continue was the only way out of Ridley's lair for the lineages that beat him.
        idle_steps = idle_steps + 1 if news.same else 0
        pickups.step(emulator, state, step, news)
        items.step(emulator, state, step, news.carrying(ITEM))
        watched = watching(watched, GAME.watch(news.memory))
        for name, test in unmet.items():
            if test(news.memory):
                holding.setdefault(name, (step, state))
            elif name in holding:
                since, at = holding.pop(name)
                broken[name] = max(broken.get(name, (0, None, 0, None)), (since, at, step - since, None), key=lambda held: held[2])
        # Tries play on through a game over: dying can be a strategy (a continue refills energy and keeps items).
        died = died or GAME.game_over(memory)
        camera.step(state)
        if news.touched & HOARDED:
            held = GAME.holdings(memory, settings)
        place = with_level(with_needs_met(GAME.place(camera.position, camera.scroll, memory, settings), news.memory, settings.asked), news.memory, settings)
        length = start_path_length + step + 1
        new = place not in known and place not in found_places
        alike = GAME.copy_kind(memory, settings)
        # Judged already on an earlier step: what beat that visit, or that visit itself, beats this longer path to the same.
        if camera.sure and (place, alike, held) != judged and refills.hold(emulator, state, held, settings):
            judged = place, alike, held
            if keep_unless_beaten(found, known, place, alike, (state, length, held, tuple(camera.position))):
                found_places.add(place)
        if new:
            gaps.append(stale + 1)
            stale = 0
        else:
            stale += 1
    pickups.end(emulator, state, step)
    won, frames = beaten_at_end(emulator, state, room_of(place), news.count if step else None, died, experience)
    if won:
        found[BEATEN, GAME.copy_kind(emulator.view(state), settings)] = [(state, start_path_length + step + 1, GAME.holdings(emulator.view(state), settings), tuple(camera.position))]
    probe_frames = pickups.probe_frames + items.probe_frames + refills.probe_frames + frames
    segment = Segment(start, found, (step + 1) * FRAMES_PER_STEP + probe_frames, gaps, bytes(pressed),
                      died, np.asarray(style, np.float16).tobytes())
    segment.anchors = camera.new_anchors
    segment.acquired = pickups.acquired
    segment.respawned_at = camera.respawned_at
    # A value that held still all try was already seen by the try that kept its start save.
    segment.watched = {name: (low, high) for name, (low, high) in watched.items() if low != high}
    segment.in_play = sorted(items.in_play)
    segment.milestones = broken | {name: (since, at, step - since + 1, state) for name, (since, at) in holding.items()}
    return segment


def keep_unless_beaten(found, known, place, alike, find):
    """A try keeps find (state, length, held, position) of kind alike at place unless a save the archive knows there, or
    one the try already kept there, beats it; it drops the ones it kept there that find beats, as the archive would
    (keep.kept). Whether it kept it."""
    visit = Visit(find[2], find[1], alike)
    mine = found.get((place, alike), [])
    if any(beats(rival, visit) for rival in known.get(place, []) + [Visit(f[2], f[1], alike) for f in mine]):
        return False
    found[place, alike] = [f for f in mine if not beats(visit, Visit(f[2], f[1], alike))] + [find]
    return True


def describe_finds(segment, emulator, settings):
    """Makes what explore found (segment.candidates) what finds.take_in takes: each with its look, and by which hoard list it was held."""
    segment.hoard_list = settings.hoard_list
    segment.candidates = [(key, (state, length, held, position, CONSOLE.sprite_look(emulator.view(state))))
                          for key, finds in segment.candidates.items() for state, length, held, position in finds]


def worker(connection, settings, seed, index):
    """
    Explores from the saves the main process sends. States travel raw both ways (the main process packs only the
    finds it keeps: states.py), and each find arrives already described (its look): reading them in the main process
    took a third of its time on a big archive while the workers waited.
    """
    emulator = switched_on(ROM)
    rng = np.random.default_rng([seed, index])  # by worker index, not pid, so a run can be reproduced exactly
    known, experience = shared_places.Known(), Experience()
    anchors = {}  # look -> origin, shared through the main process (Archive.anchors)
    # A reader thread takes tasks off the pipe as they arrive: with go_explore's PREFETCH the main process sends the next task
    # while this worker sends back a result, and two big messages crossing on a pipe deadlocked them.
    tasks = queue.SimpleQueue()

    def read_tasks():
        # The main process gone (killed, not closed) ends the worker too: waiting forever on a dead pipe left ~60
        # orphaned workers holding 30 GB on the unit (Dec 4).
        try:
            while (task := connection.recv()) is not None:
                tasks.put(task)
        except (EOFError, OSError):
            pass
        tasks.put(None)
    threading.Thread(target=read_tasks, daemon=True).start()
    # EXPLORER_PROFILE=<file>: worker 0 profiles itself, saving every 100 tasks (workers are killed, never exit cleanly).
    profile = cProfile.Profile() if os.environ.get("EXPLORER_PROFILE") and index == 0 else None
    done = 0
    while (task := tasks.get()) is not None:
        if profile:
            profile.enable()
            done += 1
        start, start_state, start_path_length, start_place, start_position, start_style, snapshot, updates, found, anchor_updates = task
        settings = dataclasses.replace(settings, **found)
        if snapshot:  # the archive's log so far (shared_places), and from now on only what follows it
            known = shared_places.Known(snapshot)
        for update in updates:
            known.add(*pickle.loads(update))
        for look, origin in anchor_updates:
            anchors[look] = origin  # the main process's choice wins over this worker's own first sighting
        segment = explore(emulator, rng, settings, known, experience, start, start_state, start_path_length, start_place, start_position, start_style, anchors)
        describe_finds(segment, emulator, settings)
        if profile:
            profile.disable()
            if done % 100 == 0:
                profile.dump_stats(os.environ["EXPLORER_PROFILE"])
        connection.send(segment)


UPDATES_PER_TASK = 50_000
SNAPSHOTS = "explorer-known"  # shared_places folders: <this>-<main process pid>-...


class Explorers:
    def __init__(self, count, settings, seed):
        context = get_context("spawn")
        pipes = [context.Pipe() for _ in range(count)]
        self._connections = [main_end for main_end, _ in pipes]
        self._listening = selectors.PollSelector()  # made once: multiprocessing's wait signs up every worker's pipe anew at each call
        for index, connection in enumerate(self._connections):
            self._listening.register(connection, selectors.EVENT_READ, index)
        self._processes = [context.Process(target=worker, args=(worker_end, settings, seed, index), daemon=True)
                           for index, (_, worker_end) in enumerate(pipes)]
        for process in self._processes:
            process.start()
        self._updates_sent = [0] * count
        self._pickled = []  # the log's updates since the newest snapshot, each pickled once for all workers
        self._anchors_sent = [0] * count
        self.count = count
        self.hoard_list, self.skills, self.odd_tries = settings.hoard_list, settings.skills, settings.odd_tries  # as every task tells its worker
        shared_places.remove_orphans(SNAPSHOTS)
        atexit.register(self._remove_snapshots)  # /dev/shm is memory: an explorer stopped mid-chunk mustn't leave them
        self._snapshots, self._unshared = {}, [False] * count  # snapshot number -> path
        self._shared_log, self._shared = None, 0  # the log list the newest snapshot is of, and how much of it that holds
        # Per worker: the snapshot it holds, and the one it will hold after each task it was sent. A snapshot goes once
        # every worker holds a newer one: a worker still starting up may not have opened the one before.
        self._holding, self._after_task = [0] * count, [deque() for _ in range(count)]

    def spare(self):
        """A process pool as big as this one, for emulation the main process waits on while the workers sit idle. Its
        processes start at its first task."""
        return workers.pool(self.count)

    def relearned(self, hoard_list, updates):
        """Workers hoard hoard_list from their next task on, with a snapshot of the rebuilt log updates."""
        self.hoard_list = hoard_list
        self._share(updates)

    def _share(self, updates):
        """The log so far as the workers' shared snapshot: each takes it with its next task, then only what follows."""
        number = max(self._snapshots, default=0) + 1
        self._snapshots[number] = shared_places.write(updates, f"{SNAPSHOTS}-{os.getpid()}-{id(self)}-{number}")
        self._updates_sent, self._pickled = [0] * self.count, []
        self._unshared, self._shared_log, self._shared = [True] * self.count, updates, len(updates)

    def send(self, worker_index, start, start_state, start_path_length, start_place, start_position, start_style, updates, anchor_log=(), **other):
        """
        updates is the main process's append-only log of (place, Visit) updates: shared with the workers as a
        snapshot (shared_places), and what follows it UPDATES_PER_TASK at a time. A rebuilt log is a new list
        (Archive.restart_worker_log): it goes as a new snapshot.
        """
        if updates is not self._shared_log:
            self._share(updates)
        newest = max(self._snapshots)
        snapshot = self._snapshots[newest] if self._unshared[worker_index] else None
        self._unshared[worker_index] = False
        queued = self._after_task[worker_index]
        queued.append(newest if snapshot else queued[-1] if queued else self._holding[worker_index])
        sent = self._updates_sent[worker_index]
        self._pickled += [pickle.dumps(update, pickle.HIGHEST_PROTOCOL) for update in updates[self._shared + len(self._pickled):]]
        batch = self._pickled[sent:sent + UPDATES_PER_TASK]
        anchors = anchor_log[self._anchors_sent[worker_index]:]
        self._connections[worker_index].send((start, start_state, start_path_length, start_place, start_position, start_style, snapshot, batch,
                                              dict(hoard_list=self.hoard_list, skills=self.skills, odd_tries=self.odd_tries) | other, anchors))
        self._updates_sent[worker_index] = sent + len(batch)
        self._anchors_sent[worker_index] += len(anchors)

    def _done(self, worker_index):
        self._holding[worker_index] = self._after_task[worker_index].popleft()
        for number in [n for n in self._snapshots if n < min(self._holding)]:
            shared_places.remove(self._snapshots.pop(number))

    def finished(self):
        """Blocks until at least one worker is done. Returns [(worker index, Segment)]."""
        results = [(ready.data, ready.fileobj.recv()) for ready, _ in self._listening.select()]
        for worker_index, _ in results:
            self._done(worker_index)
        return results

    def pids(self):
        return [process.pid for process in self._processes]

    def close(self):
        """Ends the workers at once: their unfinished tries are thrown away, and waiting for each to finish cost
        about a minute per run."""
        for process in self._processes:
            process.terminate()
        for process in self._processes:
            process.join()
        self._remove_snapshots()
        atexit.unregister(self._remove_snapshots)  # registered, a closed Explorers stayed alive with its workers' pipes
        self._listening.close()
        for connection in self._connections:
            connection.close()

    def _remove_snapshots(self):
        for path in self._snapshots.values():
            shared_places.remove(path)
        self._snapshots.clear()
