"""
A chain step's bookkeeping (chain.Step) over made-up saves on a made-up game. The archive's explorer is a script that
writes what a chunk's journal would (journal.py), so a step takes milliseconds and a kill can land at any point of it.
"""
import pickle
import zlib

import numpy as np
import pytest

import chain
import facts
import go_explore
import hoard
from explorers import BEATEN
from test_chain import tally_with_gained

MEMORY, MISSILES, JUNK = 0x2800, 100, 31
SETTINGS = {"start_state": "cache/power-on.state"}


class Killed(Exception):
    pass


class Game:
    """A made-up game: a state is its memory."""

    def memory(self, state):
        return np.frombuffer(state, np.uint8)

    view = memory


def state(missiles=5):
    memory = np.zeros(MEMORY, np.uint8)
    memory[MISSILES] = missiles
    return memory.tobytes()


def place(room, x, *items):
    return repr(("scroll", room, 0, x, 0, ("items", *items)))


class World:
    """A run holding a missile pickup (row 1, also holding a junk item byte), and the script of its archive's chunks:
    {chunk: [(place, the row it is found from, the row it beats or None)]}."""

    def __init__(self, connection):
        self.c, self.finds, self.explored, self.kill_before_writing = connection, {}, [], set()
        self.run = facts.new_run(connection, "chain step test", name="chain-step-test")
        tally = tally_with_gained([JUNK], size=MEMORY)
        with connection:
            connection.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (self.run, zlib.compress(pickle.dumps(tally))))
            connection.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 0, 0, ?)", (self.run, str(MISSILES)))
            connection.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames, counts, ammo) VALUES (?, 0, 1, ?, ?, 10, 1, ?)",
                                   [(self.run, JUNK, 1, None), (self.run, MISSILES, 5, 1)])
            connection.executemany("INSERT INTO anchors (run, look, origin, at_frames) VALUES (?, ?, ?, ?)",
                                   [(self.run, 7, "(0, 0)", 0), (self.run, 8, "(256, 0)", 5_000), (self.run, 9, "(512, 0)", 9_000)])
        self.found(self.run, 0, [(place(0, 0), None, None)], frames=5_000, missiles=0)
        self.found(self.run, 0, [(place(1, 16, (JUNK, 1)), 0, None)], frames=5_000)

    def found(self, run, chunk, finds, frames=1000, missiles=5):
        """What a chunk's journal writes in one transaction: its saves with their states and labels, the retirements of
        the saves they beat (their states deleted) and its tries."""
        c = self.c
        first = c.execute("SELECT coalesce(max(row), -1) + 1 FROM saves WHERE run = ?", (run,)).fetchone()[0]
        at, number = facts.frames_so_far(c, run) + frames, c.execute("SELECT coalesce(max(try), -1) + 1 FROM tries WHERE run = ?", (run,)).fetchone()[0]
        hoarding, listed = facts.latest_hoarding(c, run)
        with c:
            for row, (text, parent, beaten) in enumerate(finds, first):
                facts.append(c, "saves", {"run": [run], "row": [row], "chunk": [chunk], "place": [text], "parent": [parent], "replaces": [beaten],
                                          "route_from": [parent], "tail": [b"\x01"], "hoarding": [hoarding], "generation": [0], "look": [0],
                                          "supplies": [hoard.supplies_blob((float(missiles),), listed)], "found_at_frames": [at], "found_by": [number],
                                          "respawned": [0]})
                c.execute("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", (run, row, zlib.compress(state(missiles))))
                c.execute("INSERT INTO labels (run, row, area, map_y, map_x, energy, game_mode) VALUES (?, ?, 0, 0, ?, 0, 0)", (run, row, row))
                if beaten is not None:
                    c.execute("INSERT INTO retirements (run, row, at_frames) VALUES (?, ?, ?)", (run, beaten, at))
                    c.execute("DELETE FROM states WHERE run = ? AND row = ?", (run, beaten))
            facts.append(c, "tries", {"run": [run], "try": [number], "chunk": [chunk], "start": [0], "pool": ["all"], "chosen_at_frames": [at - frames],
                                      "frames_at_end": [at], "new_places": [len(finds)], "died": [0], "worker": [0]})
        facts.update_run(c, run, outcome={"chunk frames": frames, "chunk": chunk})

    def explore(self, step, archive, hold, keep_from):
        self.explored.append(step.chunk)
        if step.chunk in self.kill_before_writing:
            raise Killed
        self.found(archive, step.chunk, self.finds.pop(step.chunk, []))
        return True

    def step(self, chunk, merge_when=lambda: None, settings=SETTINGS):
        return chain.step(self.c, self.run, chunk, settings, ".", f"chain-step-test/s{chunk:02d}", 0, merge_when)

    def junk_leaves_the_item_list(self):
        """Both explorers see the junk byte change outside a pickup: it's no item byte."""
        with self.c:
            self.c.executemany("INSERT INTO outside_pickups (run, byte, at_frames) VALUES (?, ?, 0)", [(run, JUNK) for run in self.runs()])

    def runs(self):
        return [self.run] + [run for run, in self.c.execute("SELECT id FROM runs WHERE parent_run = ?", (self.run,))]

    def places_without_a_live_save(self, run):
        live = {p for p, in self.c.execute("SELECT s.place FROM saves s JOIN states t USING (run, row) WHERE s.run = ? AND s.row NOT IN "
                                           "(SELECT row FROM retirements WHERE run = ?)", (run, run))}
        return {p for p, in self.c.execute("SELECT place FROM saves WHERE run = ?", (run,))} - live


@pytest.fixture
def world(tmp_path, monkeypatch):
    world = World(facts.connect(tmp_path / "facts.sqlite"))
    monkeypatch.setattr(chain, "emulator", Game)
    monkeypatch.setattr(chain.Step, "explore", lambda step, archive, hold, keep_from: world.explore(step, archive, hold, keep_from))
    return world


def test_a_byte_leaving_the_item_list_makes_no_room_new_and_no_place_adoptable(world):
    """The step's rooms and the places it adopts were compared as spelled: after a junk byte left the item list, every
    room found again counted as new (a burst of joins, the quiet streak reset) and the archive took the run's saves at
    places it already held."""
    world.finds[1] = [(place(room, 16 * room, (JUNK, 1)), 0, None) for room in (2, 3, 4)]
    first = world.step(1)
    assert (first["rooms new to the archive"], first["joined the run"], first["quiet"]) == (3, 3, 0), first
    archive = first["archive"]
    assert go_explore.item_list(world.c, archive) == {JUNK: 0}
    world.junk_leaves_the_item_list()
    assert go_explore.item_list(world.c, archive) == {}
    world.found(world.run, 2, [(place(1, 16), 0, None)])  # the run's chunk: the pickup's place again, spelled without the junk byte
    world.finds[3] = [(place(2, 33), 0, None)]  # a known room, spelled without it
    second = world.step(3)
    assert (second["adopted"], second["rooms new to the archive"], second["joined the run"], second["quiet"]) == (0, 0, 0, 1), second


def killed():
    raise Killed


def test_a_step_killed_before_its_merge_merges_what_its_archive_found(world):
    """Killed while it waited to merge, a step had written its archive's chunk: the saves its finds beat were retired,
    their states deleted. The redo discarded the finds and kept the retirements: places without a live save, still known."""
    world.finds[1] = [(place(room, 16 * room, (JUNK, 1)), 0, None) for room in (2, 3, 4)]
    archive = world.step(1)["archive"]
    world.found(world.run, 2, [(place(6, 96, (JUNK, 1)), 0, None)])  # the run's chunk: a save the step adopts
    world.finds[3] = [(place(2, 32, (JUNK, 1)), 0, 1), (place(5, 80, (JUNK, 1)), 0, None)]  # a better visit of row 1's place; a new room
    with pytest.raises(Killed):
        world.step(3, merge_when=killed)
    rows = world.c.execute("SELECT count(*) FROM saves WHERE run = ?", (archive,)).fetchone()
    restarted = world.step(3)
    assert world.explored == [1, 3]  # not explored again: the chunk's facts are whole
    assert world.c.execute("SELECT count(*) FROM saves WHERE run = ?", (archive,)).fetchone() == rows
    assert world.places_without_a_live_save(archive) == set()
    assert (restarted["new saves"], restarted["rooms new to the archive"], restarted["joined the run"], restarted["frames"]) == (2, 1, 1, 1000), restarted
    assert world.c.execute("SELECT step, new_rooms, pickups FROM chain_steps WHERE run = ? AND chunk = 3", (world.run,)).fetchall() == [(1, 1, "[]")]
    following = world.step(5)
    assert (following["adopted"], following["rooms new to the archive"]) == (0, 0), following  # the adopted save's place and room are the archive's


def test_a_try_killed_while_exploring_leaves_the_archives_older_rows_and_anchors(world):
    """The redo's discard deleted anchors "adopted after the try began" by frames: the archive's anchors copied from its
    run keep the run's frames, the try's start was on the archive's own, lower count."""
    world.finds[1] = [(place(room, 16 * room, (JUNK, 1)), 0, None) for room in (2, 3, 4)]
    archive = world.step(1)["archive"]
    anchors = facts.anchors(world.c, archive)
    assert anchors == facts.anchors(world.c, world.run) and len(anchors) == 3
    world.found(world.run, 2, [(place(6, 96, (JUNK, 1)), 0, None)])  # the run's chunk: a save the step adopts, so the try leaves a seed
    world.kill_before_writing.add(3)
    with pytest.raises(Killed):
        world.step(3)
    world.kill_before_writing.clear()
    world.finds[3] = [(place(5, 80, (JUNK, 1)), 0, None)]
    restarted = world.step(3)
    assert world.explored == [1, 3, 3]
    assert (restarted["adopted"], restarted["new saves"], restarted["archive saves"]) == (1, 1, 6), restarted  # the seed went in once
    assert facts.anchors(world.c, archive) == anchors


def test_a_step_of_an_earlier_slot_keeps_its_rows_when_a_later_slots_killed_try_is_run_again(world):
    """A step beside its chunk had nothing to do (the haul's byte off the hoard list) and wrote no row; the next slot's
    try was killed while exploring, leaving its seeds. The restart ran the earlier slot on its own, numbering its rows
    after those seeds, and the later slot's redo discarded "its seeds and everything after": the earlier step's finds,
    under an explorer still holding them (a state not in the facts, its next chunk crashed)."""
    world.finds[1] = [(place(room, 16 * room, (JUNK, 1)), 0, None) for room in (2, 3, 4)]
    archive = world.step(1)["archive"]
    world.found(world.run, 2, [(place(6, 96, (JUNK, 1)), 0, None)])  # the run's chunk: a save a step adopts, so the killed try leaves a seed
    world.kill_before_writing.add(5)
    with pytest.raises(Killed):
        world.step(5)
    world.kill_before_writing.clear()
    world.finds[3] = [(place(5, 80, (JUNK, 1)), 0, None)]
    earlier = world.step(3)
    rows = world.c.execute("SELECT row, chunk FROM saves WHERE run = ? ORDER BY row", (archive,)).fetchall()
    world.finds[5] = [(place(7, 112, (JUNK, 1)), 0, None)]
    later = world.step(5)
    assert world.explored == [1, 5, 3, 5]
    assert world.c.execute("SELECT row, chunk FROM saves WHERE run = ? ORDER BY row", (archive,)).fetchall() == rows + [(6, 5)]
    assert (earlier["adopted"], earlier["new saves"], earlier["archive saves"]) == (1, 1, 6), earlier  # the seed went in once, with the step run first
    assert (later["adopted"], later["new saves"], later["archive saves"]) == (0, 1, 7), later


def test_a_later_slots_merge_counts_only_its_own_chunk(world):
    """A later slot's try was killed while it waited to merge; the restart ran an earlier slot first, its rows numbered
    after the later chunk's: the later merge counted them as its own new saves."""
    world.finds[1] = [(place(room, 16 * room, (JUNK, 1)), 0, None) for room in (2, 3, 4)]
    world.step(1)
    world.finds[5] = [(place(7, 112, (JUNK, 1)), 0, None)]
    with pytest.raises(Killed):
        world.step(5, merge_when=killed)
    world.finds[3] = [(place(5, 80, (JUNK, 1)), 0, None), (place(6, 96, (JUNK, 1)), 0, None)]
    earlier = world.step(3)
    later = world.step(5)
    assert world.explored == [1, 5, 3]
    assert (earlier["new saves"], earlier["rooms new to the archive"], earlier["joined the run"]) == (2, 2, 2), earlier
    assert (later["new saves"], later["rooms new to the archive"], later["joined the run"]) == (1, 1, 1), later


WON = repr(BEATEN)  # the place of the save that beat the game, as the facts spell it


@pytest.fixture
def code(tmp_path, monkeypatch):
    """A folder of its own for the code the steps run from (the world's "."): they read and write their folders in its runs."""
    (tmp_path / "cache").mkdir()
    (tmp_path / SETTINGS["start_state"]).write_bytes(state())
    monkeypatch.chdir(tmp_path)


def test_a_step_killed_before_its_merge_joins_the_save_that_beat_the_game(world, code):
    world.finds[1] = [(place(2, 32, (JUNK, 1)), 0, None)]
    world.step(1)
    world.finds[3] = [(WON, 0, None)]
    with pytest.raises(Killed):
        world.step(3, merge_when=killed)
    assert facts.beaten_rows(world.c, world.run) == []  # not the run's before the merge
    restarted = world.step(3)
    assert world.explored == [1, 3] and (restarted["goal"], restarted["joined the run"]) == (True, 1), restarted
    assert len(facts.beaten_rows(world.c, world.run)) == 1


@pytest.mark.parametrize("meanwhile", ["the haul is empty", "the chain ended"])
def test_a_step_killed_before_its_merge_merges_even_when_no_new_step_would_run(world, code, meanwhile, monkeypatch):
    """The restart's step returned "nothing to run" before it looked for a chunk left to merge (the haul's byte off the
    hoard list for a while, or the chain quiet), and run.py doesn't run a slot twice: a win that never joined the run."""
    world.finds[1] = [(place(2, 32, (JUNK, 1)), 0, None)]
    world.step(1)
    world.finds[3] = [(WON, 0, None)]
    with pytest.raises(Killed):
        world.step(3, merge_when=killed)
    if meanwhile == "the haul is empty":
        with world.c:
            world.c.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 1, 20, '')", (world.run,))
            world.c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames, counts) VALUES (?, 2, 0, ?, 2, 30, 1)", (world.run, JUNK))
        # A merge seeds nothing: with no haul it replayed every waiting pickup and read every save of the run for a stand-in.
        monkeypatch.setattr(chain, "stand_ins", lambda *_: pytest.fail("a step that only merges looked for seeds"))
    restarted = world.step(3, settings=SETTINGS | ({"chain_patience": 0} if meanwhile == "the chain ended" else {}))
    assert restarted and restarted["goal"] and world.explored == [1, 3], restarted
    assert len(facts.beaten_rows(world.c, world.run)) == 1
    assert world.c.execute("SELECT heads FROM chain_steps WHERE run = ? AND chunk = 3", (world.run,)).fetchone()[0].startswith('{"hold": "100=5"')


def test_a_step_explored_again_forgets_the_goal_of_the_try_killed_before(world, code):
    """Its finds were never written: the save that beat the game isn't in the archive."""
    world.finds[1] = [(place(2, 32, (JUNK, 1)), 0, None)]
    world.step(1)
    world.finds[3] = [(WON, 0, None)]
    world.kill_before_writing.add(3)
    with pytest.raises(Killed):
        world.step(3)
    world.kill_before_writing.clear()
    world.finds[3] = [(place(2, 48, (JUNK, 1)), 0, None)]
    restarted = world.step(3)
    assert world.explored == [1, 3, 3] and (restarted["goal"], restarted["joined the run"]) == (False, 0), restarted


ROOM_FOR, POINTER = 150, 200  # a counter (5 per pickup), and a pickup log's pointer: its slots follow it


def test_a_pickup_log_leaving_the_item_list_makes_no_room_new_and_no_place_adoptable(world):
    """--possessions: the run's second pickup shows its log (hoard.pickup_log) after the archive was made. The archive
    drops the log's bytes with its run (it reads the run's pickups too), so rooms and places both spelled with them stay
    the rooms and places they were, through a step killed before its merge as well."""
    c, run = world.c, world.run
    facts.update_run(c, run, settings={"flags": ["--possessions", "--doubling"]})
    logged = ((ROOM_FOR, 5), (POINTER, 1), (POINTER + 1, 7))
    tally = tally_with_gained([ROOM_FOR, POINTER, POINTER + 1, POINTER + 2], size=MEMORY)
    with c:
        c.execute("UPDATE tallies SET tally = ? WHERE run = ?", (zlib.compress(pickle.dumps(tally)), run))
        c.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames, counts) VALUES (?, 0, 1, ?, ?, 10, 1)", [(run, b, v) for b, v in logged])
    world.found(run, 0, [(place(1, 16, *logged), 0, None)])
    world.finds[1] = [(place(room, 16 * room, *logged), 0, None) for room in (2, 3, 4)]
    first = world.step(1)
    assert (first["rooms new to the archive"], first["joined the run"]) == (3, 3), first
    archive = first["archive"]
    assert go_explore.item_list(c, archive) == go_explore.item_list(c, run) == {ROOM_FOR: 0, POINTER: 0, POINTER + 1: 0}
    with c:
        c.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames, counts) VALUES (?, 2, 1, ?, ?, 20000, 1)",
                      [(run, ROOM_FOR, 10), (run, POINTER, 2), (run, POINTER + 2, 8)])
    assert go_explore.item_list(c, archive) == go_explore.item_list(c, run) == {ROOM_FOR: 5}
    owned = (ROOM_FOR, 5)
    world.found(run, 2, [(place(1, 16, owned), 0, None)])  # the run's chunk: a place the archive holds, spelled without the log
    world.finds[3] = [(place(2, 33, owned), 0, None)]  # a known room, spelled without it
    with pytest.raises(Killed):
        world.step(3, merge_when=killed)
    second = world.step(3)
    assert world.explored == [1, 3]
    assert (second["adopted"], second["rooms new to the archive"], second["joined the run"], second["quiet"]) == (0, 0, 0, 1), second
    world.finds[5] = [(place(2, 34, (ROOM_FOR, 15)), 0, None), (place(2, 35, (ROOM_FOR, 10)), 0, None)]  # 15 is 10's map: one new room
    third = world.step(5)
    assert (third["rooms new to the archive"], third["joined the run"]) == (1, 1), third
