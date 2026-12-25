"""Pieces once tested beside the in-run chain (chain.py, removed Dec 10): acquisitions, hoarding, item bytes, the goal, run.py's guards."""
import dataclasses
import json
import pickle
import subprocess
import zlib

import numpy as np
import pytest

import explorers
import go_explore
import facts
import hoard
import keep
import starts
from archive import Archive
from finds import Taken
from states import Store


def kept_save(index, step, memory):
    return Taken(index, new=False, state=b"", memory=memory, player=(None, None), step=step)


def tally_with_gained(gained, size=4096):
    tally = hoard.new_tally(np.zeros(size, np.uint8))
    tally["steps"] = 1000
    tally["up"][gained] = 3
    mask = np.isin(np.arange(size), gained)
    tally["away"] = {("room", 0, 0): mask, ("room", 0, 1): mask}
    return tally


def test_an_acquisition_waits_for_the_first_kept_save_holding_exactly_its_value():
    from types import SimpleNamespace
    import go_explore
    memory = lambda value: np.array([0, value])
    rows = list(range(100, 110))
    pending, acquired = set(), {}
    pickup = SimpleNamespace(acquired=[(1, 16)])  # its try kept no save holding it
    assert go_explore.confirm_acquisitions(pending, pickup, [kept_save(1, 5, memory(0))], acquired, rows) == []
    later = SimpleNamespace(acquired=[])
    assert go_explore.confirm_acquisitions(pending, later, [kept_save(2, 9, memory(20)), kept_save(3, 7, memory(16))], acquired, rows) == [(103, 1, 16)]
    assert pending == set()


def test_a_fork_route_leads_into_the_run_it_resumed(tmp_path):
    c = facts.connect(tmp_path / "facts.sqlite")
    base = facts.new_run(c, "base")
    fork = facts.new_run(c, "fork", parent_run=base)
    facts.append(c, "saves", {"run": [base, fork, fork], "row": [0, 1, 2], "route_from": [None, 0, 1], "tail": [b"\x01\x02", b"\x03", b"\x04"]})
    assert facts.buttons(c, fork, 2) == b"\x01\x02\x03\x04"


def test_a_route_is_read_from_a_file_from_before_came_from(tmp_path):
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "power-on")
    with c:
        facts.append(c, "saves", {"run": [run] * 2, "row": [0, 1], "route_from": [None, 0], "tail": [b"a", b"b"]})
        c.execute(f"ALTER TABLE main.{facts.rows_table(c, 'saves')} DROP COLUMN came_from")
    assert facts.buttons(facts.reader(tmp_path / "facts.sqlite"), run, 1) == b"ab"


def test_an_imported_saves_route_goes_on_in_the_run_it_came_from_or_is_refused(tmp_path):
    c = facts.connect(tmp_path / "facts.sqlite")
    first = facts.new_run(c, "power-on")
    second = facts.new_run(c, "from its saves", parent_run=first, start_kind=facts.RUN_SAVES)
    third = facts.new_run(c, "from the second's", parent_run=second, start_kind=facts.RUN_SAVES)
    facts.append(c, "saves", {"run": [first] * 5, "row": [0, 1, 2, 9, 10], "route_from": [None, 0, 1, 1, None], "tail": [b"", b"a", b"b", b"wrong", None]})
    facts.append(c, "saves", {"run": [second] * 5, "row": [0, 1, 2, 3, 4], "route_from": [None, 0, None, None, 9], "tail": [b"", b"c", b"", b"", b"d"],
                              "came_from": [2, None, 10, None, None]})
    facts.append(c, "saves", {"run": [third] * 2, "row": [0, 1], "route_from": [None, 0], "tail": [b"", b"e"], "came_from": [1, None]})
    assert facts.buttons(c, third, 1) == b"abce"
    from_a_file_without_tails, from_before_came_from, through_a_row_it_lacks = 2, 3, 4
    for row in (from_a_file_without_tails, from_before_came_from, through_a_row_it_lacks):
        with pytest.raises(LookupError, match="no route"):
            facts.buttons(c, second, row)


def test_an_item_bit_below_the_highest_is_still_an_acquisition():
    """Morph Ball (16) then Long Beam (20) on one lineage, Bombs (17) on another: three acquisitions, at every filter."""
    from types import SimpleNamespace
    import news
    import go_explore
    memory = lambda value: np.array([0, value])
    pending, acquired, noted = set(), {}, []
    for value, row in ((16, 100), (20, 101), (17, 102), (16, 103)):
        try_ = SimpleNamespace(acquired=[(1, value)])
        noted += go_explore.confirm_acquisitions(pending, try_, [kept_save(row - 100, 3, memory(value))], acquired, list(range(100, 110)))
    assert noted == [(100, 1, 16), (101, 1, 20), (102, 1, 17)]
    both = 16 | 20, 20  # what a worker that saw both has seen
    assert news.brings(17, both) and not news.brings(20, both)


def test_no_idle_start_during_a_freeze_that_may_be_a_pickup():
    import listening
    assert listening.presses_start(listening.GAME.idle_steps, [], 0)
    assert not listening.presses_start(listening.GAME.idle_steps, [(4216, 17)], 40)  # mid-jingle (54-56 steps)
    assert listening.presses_start(listening.GAME.idle_steps, [(4216, 17)], listening.GAME.listen_steps)  # a game over still gets START
    assert not listening.presses_start(listening.GAME.idle_steps - 1, [], 0)


def test_a_short_freeze_doesnt_ride_along_with_a_pickups():
    """gen13: 1382 = 7 rose in a short freeze; a probe that found the game listening again decided nothing, so it
    could stay waiting into the missiles' jingle and pass as long."""
    import listening
    memory = np.zeros(2000, np.uint8)
    memory[1382], memory[4] = 7, 16
    waiting, since, at, heard = listening.watched_freeze([], 0, 0, 100, True, [1382], memory)  # a junk freeze starts
    waiting, since, at, heard = listening.watched_freeze(waiting, since, at, 106, False, [77], memory)  # it listens: too short
    assert heard == [] and waiting == []
    waiting, since, at, heard = listening.watched_freeze(waiting, since, at, 140, True, [4], memory)  # the pickup's jingle
    assert waiting == [(4, 16)] and since == 140
    waiting, since, at, heard = listening.watched_freeze(waiting, since, at, 196, False, [9], memory)  # it ends
    assert heard == [(4, 16)] and waiting == []


def test_a_byte_the_run_acquired_stays_hoarded_when_a_twin_would_win():
    """Bytes that moved together keep one of them: a lower-numbered mirror could stand in for current missiles."""
    import hoard
    tally = hoard.new_tally(np.zeros(4300, np.uint8))
    tally["steps"], tally["up"][[100, 4217]], tally["down"][[100, 4217]], tally["small"][[100, 4217]] = 1000, 3, 30, 33
    mask = np.isin(np.arange(4300), [100, 4217])
    tally["away"] = {("room", 0, 0): mask, ("room", 0, 1): mask}
    assert "4217" not in hoard.learn(tally, ()) and "100" in hoard.learn(tally, ())
    assert "4217" in hoard.learn(tally, {4217})
    assert hoard.why_not_listed(tally, 4217)["moved with"] == [100]


def test_a_value_of_zero_is_no_acquisition():
    import listening
    assert not listening.noted({}, 1392, 0) and listening.noted({}, 1392, 4)


def test_run_py_tidies_chunk_folders_only_and_stops_its_leftovers(tmp_path):
    import run as run_py
    for name in ("c01", "c02", "c09"):
        (tmp_path / name).mkdir()
    (tmp_path / "metrics").mkdir()
    assert sorted(p.name for p in run_py.older_folders(tmp_path, 5)) == ["c01", "c02"]
    processes = {11: ["python", "-u", "go_explore.py", "gen14/c03", "--seed", "3"], 13: ["python", "-u", "go_explore.py", "gen14/c04"],
                 14: ["python", "-u", "go_explore.py", "gen15/c01"], 15: ["vim", "gen14/c03"]}
    assert run_py.leftovers("gen14", processes) == [11, 13]


def test_a_name_table_flip_is_no_camera_move():
    import reckoning
    assert reckoning.camera_move((0, 0), (0, 240)) == (0, 0) and reckoning.camera_move((0, 0), (8, 0)) == (8, 0)
    assert reckoning.camera_move((500, 0), (4, 0)) == (16, 0)  # the short way round
    assert not reckoning.room_load((0, 0), (256, 0)) and reckoning.room_load((0, 0), (100, 0))


def test_run_py_refuses_to_move_a_run_back_to_older_code_unless_told(tmp_path, capsys):
    import run as run_py
    git = lambda *args: subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q")
    for k in range(2):
        (tmp_path / "f").write_text(str(k))
        git("add", "f")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", str(k))
    new, old = git("rev-parse", "HEAD"), git("rev-parse", "HEAD~1")
    state, state_path = {}, tmp_path / "state.json"
    assert run_py.pinned(tmp_path, {}, state, state_path) == new and json.loads(state_path.read_text())["code"] == new
    git("checkout", "-q", "--detach", "HEAD~1")
    with pytest.raises(SystemExit):
        run_py.pinned(tmp_path, {"code": "HEAD~1"}, state, state_path)
    assert run_py.pinned(tmp_path, {"code_rollback": True}, state, state_path) == old
    assert f"code {new[:9]} -> {old[:9]}" in capsys.readouterr().out
    # Noted short, as before Dec 25: the same code, however long git's short names have grown since.
    for short in (old[:7], old[:8]):
        state["code"] = short
        assert run_py.pinned(tmp_path, {}, state, state_path) == old == json.loads(state_path.read_text())["code"]
    assert "code " not in capsys.readouterr().out


def test_real_kraid_hp_skips_the_fake_kraid():
    """Grading only. A type-0C enemy at y=104 with 16 HP is a fake Kraid; the real one has 96 HP, lower on screen."""
    from metroid.memory import kraid_hp
    memory = np.zeros(0x500, np.uint8)
    memory[0x74], memory[0x4F], memory[0x50] = 0x12, 29, 8  # Kraid's room
    memory[0x400], memory[0x408], memory[0x40B] = 104, 0x0C, 16  # slot 0: the fake
    assert kraid_hp(memory) is None
    memory[0x410], memory[0x418], memory[0x41B] = 180, 0x0D, 96  # slot 1: the real one
    assert kraid_hp(memory) == 96
    memory[0x50] = 7  # the corridor next door: type 0C/0D enemies there aren't Kraid
    assert kraid_hp(memory) is None


def test_a_try_watches_kraids_lowest_hp_and_his_death_in_his_room():
    from explorers import watching
    from metroid.grading import watch
    from metroid.memory import KRAID_STATUE, at
    memory = np.zeros(0x2000, np.uint8)
    assert watch(memory) == {}  # outside his room
    memory[0x74], memory[0x4F], memory[0x50] = 0x12, 29, 8
    memory[0x410], memory[0x418], memory[0x41B] = 180, 0x0D, 96
    ranges = watching({}, watch(memory))
    memory[0x41B] = 70
    ranges = watching(ranges, watch(memory))
    memory[at(KRAID_STATUE)] = 0x83
    memory[0x418] = 0
    assert watching(ranges, watch(memory)) == {"kraid hp": (70, 96), "kraid dead": (0, 1)}


def test_the_game_is_beaten_when_start_never_gets_it_listening():
    """The run's goal (listening.beaten): Metroid's ending ignores input however long START is pressed; play doesn't."""
    import os
    from emulator import Emulator
    from explorers import ROM
    from listening import beaten
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    endings = [state for state in ("cache/ending-honest.state", "cache/ending.state") if os.path.exists(state)]
    assert "cache/ending-honest.state" in endings and all(beaten(emulator, open(state, "rb").read())[0] for state in endings)
    assert not beaten(emulator, open("cache/chain-first-missiles.state", "rb").read())[0]


class TakesOnly:
    """A made-up game, as much of an emulator as listening.beaten uses: a clock that runs unless paused (hung: only so many of its bytes do)
    and shows in the picture, and of all the buttons only those in `takes` do anything (START pauses, any other walks).
    Clock and position fill 8 bytes each: a few bytes apart is still a frozen game (the game profile's frozen_diff)."""
    CLOCK, X, PAUSED = slice(0, 8), slice(8, 16), 16

    def __init__(self, *takes, hung=8):
        from controls import button_mask
        self.start, self.walks = (button_mask(*(b for b in takes if (b == "START") == pauses)) for pauses in (True, False))
        self.ram, self.running = np.zeros(17, np.uint8), hung

    def load(self, state):
        self.ram = np.frombuffer(state, np.uint8).copy()

    def save(self):
        return self.ram.tobytes()

    def memory(self):
        return self.ram

    def scroll(self, state):
        return (0, 0)

    def picture(self):
        return self.ram[self.CLOCK].copy()

    def run(self, buttons, frames, picture=False):
        if buttons & self.start:
            self.ram[self.PAUSED] ^= 1
        if not self.ram[self.PAUSED]:
            self.ram[:self.running] += np.uint8(frames % 256)
            self.ram[self.X] += np.uint8(bool(buttons & self.walks))


def test_a_game_that_takes_start_is_not_beaten_though_the_directions_do_nothing():
    """Two runs "beat" Metroid mid-game: the player out of bounds, the directions doing nothing for good, a crawler
    walking on in the picture, and START pausing and unpausing all the while. The rule only asked the directions."""
    from listening import beaten
    state = bytes(17)
    assert beaten(TakesOnly(), state)[0]  # the ending: nothing is taken
    assert not beaten(TakesOnly("START"), state)[0]
    assert not beaten(TakesOnly("RIGHT"), state)[0] and not beaten(TakesOnly("START", "RIGHT"), state)[0]


@pytest.mark.parametrize("button", ["UP", "DOWN", "A", "B"])
def test_a_game_that_takes_only_one_other_button_is_not_beaten(button):
    """The tiny game, Dec 24: halfway over a ledge she could only go DOWN, a shot flew by, and the run stopped as won, no boss dead."""
    from listening import beaten
    assert not beaten(TakesOnly(button), bytes(17))[0]


@pytest.mark.parametrize("hung", [0, 1, 4])
def test_a_game_that_hangs_is_not_beaten(hung):
    """A hard freeze ignores every button for good too, START included, and a clock or two may run on: the ending goes on by itself (the credits)."""
    from listening import beaten
    assert not beaten(TakesOnly(hung=hung), bytes(17))[0]


@pytest.mark.parametrize("state", ["cache/false-win-off.state", "cache/false-win-on.state"])
def test_the_player_out_of_bounds_mid_game_is_no_win(state):
    """The saves two go_explore runs stopped at, "the game is beaten" (Dec 8; the states aren't committed)."""
    import os
    from emulator import Emulator
    from explorers import ROM
    from listening import beaten
    if not os.path.exists(state):
        pytest.skip(f"{state} isn't here")
    assert not beaten(Emulator(os.environ["QUICKNES_CORE"], ROM), open(state, "rb").read())[0]


def test_an_emulator_on_a_stale_shim_says_to_restart_nix_develop(tmp_path):
    """A run whose shell was entered before the shim gained a function loads the old library: say so, not AttributeError."""
    import os
    import subprocess
    import pytest
    from emulator import Emulator
    from explorers import ROM
    old = tmp_path / "old.c"
    old.write_text("void shim_run(void) {}\n")
    subprocess.run(["cc", "-shared", "-fPIC", str(old), "-o", str(tmp_path / "libold.so")], check=True)
    with pytest.raises(RuntimeError, match="Restart nix develop"):
        Emulator(os.environ["QUICKNES_CORE"], ROM, shim_path=str(tmp_path / "libold.so"))


def test_item_bytes_are_pickup_bytes_that_stay_not_ammo():
    import numpy as np
    import hoard
    tally = hoard.new_tally(np.zeros(8, np.uint8))
    tally["steps"] = 1000
    tally["up"][[1, 2]] = [3, 6]  # 1: an item byte, 2: missiles (refilled now and then)
    tally["down"][2] = 40  # missiles drop in small steps
    tally["small"][2] = 46
    tally["away"] = {"a": np.array([0, 1, 1, 0, 0, 0, 0, 0], bool), "b": np.array([0, 1, 1, 0, 0, 0, 0, 0], bool)}
    freezes = [{1: 16, 2: 5}]  # one pickup's freeze raised both
    assert hoard.item_bytes(tally, freezes) == [1]


def test_a_byte_only_ever_gained_counts_as_an_item_with_no_pickup_but_no_clock_does():
    import numpy as np
    import hoard
    OPEN, RESET_ONCE, CLOCK, ONE_ROOM = 1, 2, 3, 4
    tally = hoard.new_tally(np.zeros(8, np.uint8))
    tally["steps"] = 10_000
    tally["up"][[OPEN, RESET_ONCE, CLOCK, ONE_ROOM]] = [10, 40, 30, 10]
    tally["down"][RESET_ONCE] = 1
    beside = np.zeros(8, bool)
    beside[[OPEN, RESET_ONCE, CLOCK]] = True
    tally["away"] = {"at the door": beside | (np.arange(8) == ONE_ROOM), "beside it": beside}
    items = lambda **options: go_explore.items_with((), tally, [], {CLOCK: 0, OPEN: 123}, **options)
    assert items() == [] and items(lasting_changes=True) == [OPEN]


@pytest.mark.parametrize("events, marked", [
    ([("mark", 5), ("pickup", 9)], False),  # P4's missile room: marked when she died on a pickup's step
    ([("pickup", 3), ("mark", 5)], True),
    ([("mark", 5), ("pickup", 9), ("mark", 12)], True),  # a list that records doors too
    ([("mark", 5), ("pickup", 9), ("mark", 9)], True),  # one try's
    ([("mark", 0), ("pickup", 9)], True)])  # a clock: it changed while nobody played
def test_a_byte_marked_outside_a_pickup_returns_with_a_later_pickup(tmp_path, events, marked):
    c = facts.connect(tmp_path / "facts.sqlite")
    parent = facts.new_run(c, "a run")
    child = facts.new_run(c, "its fork", parent_run=parent)
    with c:
        for event, at in events:
            facts.append(c, "outside_pickups", {"run": [parent], "byte": [4218], "at_frames": [at]}) if event == "mark" else facts.append(
                c, "acquisitions", {"run": [parent], "chunk": [0], "row": [0], "byte": [4218], "value": [at], "at_frames": [at]})
    for run in (parent, child):
        assert (4218 in (facts.outside_pickups(c, run) or {})) == marked


def test_a_pickup_made_before_a_mark_but_confirmed_after_it_doesnt_bring_the_byte_back():
    """Three tries: picked up, changed outside a pickup, the first kept save holding it."""
    from types import SimpleNamespace
    memory = np.zeros(8192, np.uint8)
    memory[4218] = 5
    pending, acquired, in_play = set(), {}, {}
    came_back = []
    for at, (picked_up, changed, kept) in enumerate([([(4218, 5)], (), []), ((), {4218}, []), ((), (), [kept_save(0, 3, memory)])], start=10):
        try_ = SimpleNamespace(acquired=picked_up, in_play=changed)
        came_back += [b for _, b, _ in go_explore.confirm_acquisitions(pending, try_, kept, acquired, [100]) if hoard.returned(in_play, b)]
        in_play |= dict.fromkeys(go_explore.newly_outside(try_, in_play, pending), at)
    assert not came_back and in_play == {4218: 11}


def test_facts_from_when_a_byte_was_marked_once_take_it_again(tmp_path):
    c = facts.connect(tmp_path / "facts.sqlite")
    with c:
        facts.append_blocks(c, 1, 0, [facts.Block.of("saves", {"row": [0], "place": ["('scroll', 0, 0, 0, 0)"]})])  # SQLite won't rename a table beside packed ones
    c.execute("DROP TABLE outside_pickups")
    c.execute("CREATE TABLE outside_pickups (run INTEGER, byte INTEGER, at_frames INTEGER, PRIMARY KEY (run, byte))")
    c.execute("INSERT INTO outside_pickups VALUES (1, 4230, 5), (1, 7, 0)")
    c.commit()
    c.close()
    for _ in range(2):
        c = facts.connect(tmp_path / "facts.sqlite")
        with c:
            facts.append(c, "outside_pickups", {"run": [1], "byte": [4230], "at_frames": [9]}, otherwise="IGNORE")
        assert c.execute("SELECT byte, at_frames FROM outside_pickups ORDER BY rowid").fetchall() == [(4230, 5), (7, 0), (4230, 9)]
        c.close()


def test_item_bytes_leave_out_bytes_seen_changing_outside_a_pickup():
    import numpy as np
    import hoard
    tally = hoard.new_tally(np.zeros(8, np.uint8))
    tally["steps"] = 1000
    tally["up"][[1, 3]] = [3, 2]  # 1: tanks; 3: a clock, or a list that also records doors
    tally["away"] = {"a": np.array([0, 1, 0, 1, 0, 0, 0, 0], bool), "b": np.array([0, 1, 0, 1, 0, 0, 0, 0], bool)}
    freezes = [{1: 2, 3: 9}]
    assert hoard.item_bytes(tally, freezes) == [1, 3]
    assert hoard.item_bytes(tally, freezes, in_play={3}) == [1]


def test_an_item_held_in_one_room_is_listed_though_a_supply_there_is_not():
    import numpy as np
    import hoard
    tally = hoard.new_tally(np.zeros(8, np.uint8))
    tally["steps"] = 1000
    tally["up"][[1, 2]] = 3  # 1: a pickup raised it; 2: goes up and stays, but no pickup raised it
    tally["away"] = {"a": np.array([0, 1, 1, 0, 0, 0, 0, 0], bool), "b": np.zeros(8, bool)}
    assert hoard.item_bytes(tally, [{1: 16}]) == [1]
    assert "2" not in hoard.learn(tally, ())



def test_run_py_starts_only_in_a_memory_capped_scope(tmp_path):
    """An uncapped run that outgrows the machine takes it down; capped, only its scope goes."""
    import run as run_py
    scope = tmp_path / "user.slice" / "run-1.scope"
    scope.mkdir(parents=True)
    (scope / "memory.max").write_text("max\n")
    assert run_py.unsafe_scope(scope, ram=64e9)
    (scope.parent / "memory.max").write_text(f"{44 * 2**30}\n")
    assert run_py.memory_cap(scope) == 44 * 2**30 and run_py.unsafe_scope(scope, ram=64e9) is None
    assert run_py.unsafe_scope(scope, ram=32e9)  # a cap above the machine's memory caps nothing


def test_a_child_run_lists_the_items_its_parent_picks_up_later(tmp_path):
    """gen17's chain archive kept the item list of the day it was made: three bytes its run picked up later never joined
    it."""
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "item list test")
    tally = tally_with_gained([4215, 4230], size=4300)
    with c:
        c.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (run, zlib.compress(pickle.dumps(tally))))
        c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, 3, 4215, 1, 0)", (run,))
    archive = facts.new_run(c, "its child", parent_run=run)
    with c:
        c.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (archive, zlib.compress(pickle.dumps(tally))))
    assert go_explore.item_list(c, archive) == go_explore.item_list(c, run) == [4215]
    with c:
        c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 2, 9, 4230, 2, 100)", (run,))
    assert go_explore.item_list(c, run) == go_explore.item_list(c, archive) == [4215, 4230]


def test_a_child_run_drops_an_item_byte_its_parent_drops(tmp_path):
    """A chain archive's item list only grew: a byte its run saw changing outside a pickup after the archive was made
    stayed in the archive's own list."""
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "item list test")
    tally = tally_with_gained([4215, 4230], size=4300)
    with c:
        c.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (run, zlib.compress(pickle.dumps(tally))))
        c.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, 3, ?, 1, 0)", [(run, 4215), (run, 4230)])
        c.execute("INSERT INTO outside_pickups (run, byte, at_frames) VALUES (?, 7, 0)", (run,))
    archive = facts.new_run(c, "its child", parent_run=run)
    assert set(go_explore.item_list(c, archive)) == set(go_explore.item_list(c, run)) == {4215, 4230}
    with c:
        c.execute("INSERT INTO outside_pickups (run, byte, at_frames) VALUES (?, 4230, 100)", (run,))
    assert set(go_explore.item_list(c, run)) == {4215}
    assert set(go_explore.item_list(c, archive)) == {4215}
    assert facts.outside_pickups(c, archive).keys() == {7, 4230}  # what its explorer takes up at its next chunk (go_explore.explore_chunk)
    assert facts.outside_pickups(c, facts.new_run(c, "a run before its first chunk")) is None


def all_off():
    """A policy with every option off, and the keep rule the code runs."""
    return go_explore.Policy(**{f.name: False for f in dataclasses.fields(go_explore.Policy) if f.name != "keep_rule"})


def test_every_option_of_how_a_try_plays_is_in_the_policy():
    """One left out isn't noted, and a later chunk without it isn't refused: --skills was (Dec 23)."""
    options = {f.name for f in dataclasses.fields(explorers.Settings)} - set(explorers.FOUND_IN_PLAY)
    never_noted = {"steps_per_segment"}  # no run has used another; every policy pinned so far would now be refused
    assert options - {f.name for f in dataclasses.fields(go_explore.Policy)} == never_noted


@pytest.mark.parametrize("dropped, resumes", [(False, True), (0, True), (None, True), (True, False), (3, False)])
def test_a_run_resumes_after_an_option_is_deleted_only_if_it_had_it_off(tmp_path, dropped, resumes):
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "test")
    policy = all_off()
    stored = go_explore.as_noted(policy) | {"a_deleted_option": dropped}
    facts.update_run(connection, run, policy=json.dumps(stored))
    if resumes:
        go_explore.pin_policy(connection, run, policy)
    else:
        with pytest.raises(SystemExit):
            go_explore.pin_policy(connection, run, policy)


def test_a_run_pinned_before_the_dec_18_choice_cleanup_resumes_with_the_deleted_options_off(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "test")
    policy = all_off()
    deleted = {"ucb": False, "debt_share": 0.0, "debt_context": False, "stronger_finds": False, "steep_finds": False, "record_budget": False}
    facts.update_run(connection, run, policy=json.dumps(go_explore.as_noted(policy) | deleted))
    go_explore.pin_policy(connection, run, policy)


# What a policy pinned before Dec 20 named of the learned value, all off.
VALUE_ERA = {"value_shuffled": False, "value_few": 0, "monotone_prior": False, "find_weights": False, "value_narrow": False,
             "value_full": False, "value_slim": False, "acquisition_finds": False}


@pytest.mark.parametrize("value_off, prefer_young, refused", [(False, False, "learned value"), (False, True, "learned value"),
                                                              (True, False, "--prefer-young off"), (True, True, None)])
def test_a_run_that_chose_by_the_learned_value_is_refused(tmp_path, value_off, prefer_young, refused):
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "test")
    policy = all_off()
    facts.update_run(connection, run, policy=json.dumps(go_explore.as_noted(policy) | VALUE_ERA | {"value_off": value_off, "prefer_young": prefer_young}))
    if refused is None:
        go_explore.pin_policy(connection, run, policy)
        return
    with pytest.raises(SystemExit, match=refused):
        go_explore.pin_policy(connection, run, policy)


def test_a_run_whose_list_left_items_out_is_refused_wherever_its_saves_would_be_read(tmp_path):
    """--gear-items marked entries "~": read as items like any other, a fork's first sightings would come out otherwise."""
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "GC1")
    facts.update_run(connection, run, policy=json.dumps(go_explore.as_noted(all_off()) | {"gear_items": True}))
    with connection:
        facts.append(connection, "saves", {"run": [run], "row": [0], "place": ["('scroll', 0, 0, 0, 0)"], "inherits": [0]})
        facts.append(connection, "hoardings", {"run": [run], "id": [0], "at_frames": [0], "list": ["263,4216&1,4231&2~"], "chunk": [0]})
    starts.write(connection, run, Archive(states=Store(connection), run=run, hoard_list="263,4216&1,4231&2~"), tmp_path / "start.sqlite")
    for read in (lambda: go_explore.check_policy(connection, run, all_off()), lambda: go_explore.resumed(connection, run, fork=run + 1),
                 lambda: go_explore.imported(connection, None, None, go_explore.new_archive(connection, run + 1, all_off()), run),
                 lambda: starts.opened(tmp_path / "start.sqlite", facts.connect(tmp_path / "fork.sqlite"))):
        with pytest.raises(SystemExit, match="gear-items"):
            read()
    assert hoard.entries("263,4216&1,4231&2~") == ["263", "4216&1", "4231&2"]  # its facts are still read (viewer)


@pytest.mark.parametrize("rule", ["healthiest of nested items, one per line of progress", "healthiest of nested items, progress before supplies"])
def test_a_run_kept_by_fight_progress_is_refused_wherever_its_saves_would_be_read(tmp_path, rule):
    """F2 and F3 (Dec 20): kept by another rule, or their hoard list read as bytes, their saves would come out wrong."""
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "test")
    facts.update_run(connection, run, policy=json.dumps(go_explore.as_noted(all_off()) | {"keep_rule": rule}))
    with connection:
        facts.append(connection, "saves", {"run": [run], "row": [0], "place": ["('scroll', 0, 0, 0, 0)"], "inherits": [0]})
        facts.append(connection, "hoardings", {"run": [run], "id": [0], "at_frames": [0], "list": ["263,@1099<room_8_14"], "chunk": [0]})
    reads = {"a chunk of it": lambda: go_explore.check_policy(connection, run, all_off()),
             "a resume or fork": lambda: go_explore.resumed(connection, run, fork=run + 1),
             "an import": lambda: go_explore.imported(connection, None, None, go_explore.new_archive(connection, run + 1, all_off()), run)}
    for read in reads.values():
        with pytest.raises(SystemExit, match="fight-progress"):
            read()


def test_a_run_refuses_a_changed_option(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "test")
    policy = all_off()
    go_explore.pin_policy(connection, run, policy)
    with pytest.raises(SystemExit):
        go_explore.pin_policy(connection, run, dataclasses.replace(policy, item_age=True))


NEWER = ["dream", "learn_skills", "odd_tries", "item_age", "proven_stays", "supplies_stay", "proven_health"]


@pytest.mark.parametrize("name", NEWER)
def test_a_run_pinned_before_an_option_existed_never_had_it_whatever_todays_default(tmp_path, monkeypatch, name):
    """Turning an option on by default would have changed every older run in mid-run, without a word."""
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "test")
    before = {k: v for k, v in go_explore.as_noted(all_off()).items() if k not in NEWER}
    facts.update_run(connection, run, policy=json.dumps(before))
    on = dataclasses.replace(all_off(), **{name: True})
    monkeypatch.setattr(go_explore, "policy_of", lambda args: on)  # today's default
    with pytest.raises(SystemExit, match=f"--{name.replace('_', '-')}"):
        go_explore.pin_policy(connection, run, on)
    go_explore.pin_policy(connection, run, all_off())


@pytest.mark.parametrize("ran", [None, False, True])
def test_once_an_option_is_the_behaviour_only_runs_that_had_it_go_on(tmp_path, monkeypatch, ran):
    """One pinned before the option existed never named it (None): it had it off."""
    connection = facts.connect(tmp_path / "facts.sqlite")
    before = go_explore.as_noted(all_off())
    monkeypatch.setattr(go_explore, "BUILT_IN", go_explore.BUILT_IN | {"since_deleted"})
    old, new = facts.new_run(connection, "pinned before"), facts.new_run(connection, "pinned since")
    facts.update_run(connection, old, policy=json.dumps(before | ({} if ran is None else {"since_deleted": ran})))
    if ran:
        go_explore.pin_policy(connection, old, all_off())
    else:
        with pytest.raises(SystemExit, match="--since-deleted off"):
            go_explore.pin_policy(connection, old, all_off())
    go_explore.pin_policy(connection, new, all_off())
    go_explore.pin_policy(connection, new, all_off())


@pytest.mark.parametrize("option", sorted(go_explore.BUILT_IN))
def test_a_run_that_never_named_an_option_now_the_behaviour_goes_on_only_if_policies_didnt_name_it_then(tmp_path, option):
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "test")
    facts.update_run(connection, run, policy=json.dumps({k: v for k, v in go_explore.as_noted(all_off()).items() if k != option}))
    if option in go_explore.BUILT_IN_UNNAMED:
        go_explore.pin_policy(connection, run, all_off())
    else:
        with pytest.raises(SystemExit, match=f"--{option.replace('_', '-')} off, which this code no longer has"):
            go_explore.pin_policy(connection, run, all_off())


@pytest.mark.parametrize("option", NEWER)
def test_a_run_keeps_its_options(tmp_path, option):
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "test")
    args = go_explore.parse_arguments(["test"])[0]
    policy = go_explore.policy_of(args)
    go_explore.pin_policy(connection, run, policy)
    go_explore.pin_policy(connection, run, policy)
    with pytest.raises(SystemExit):
        go_explore.pin_policy(connection, run, dataclasses.replace(policy, **{option: not getattr(policy, option)}))


def test_an_option_and_the_one_that_takes_its_place_are_refused_together(capsys):
    with pytest.raises(SystemExit):
        go_explore.parse_arguments(["test", "--proven-stays", "--supplies-stay"])
    assert "give one of them" in capsys.readouterr().err


@pytest.mark.parametrize("built_in", sorted(go_explore.BUILT_IN))
def test_a_run_resumes_after_an_option_is_built_in_only_if_it_had_it_on(tmp_path, built_in):
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "test")
    policy = all_off()
    facts.update_run(connection, run, policy=json.dumps(go_explore.as_noted(policy) | {built_in: True}))
    go_explore.pin_policy(connection, run, policy)
    facts.update_run(connection, run, policy=json.dumps(go_explore.as_noted(policy) | {built_in: False}))
    with pytest.raises(SystemExit):
        go_explore.pin_policy(connection, run, policy)


def test_a_run_kept_by_the_rule_before_higher_counters_goes_on_only_as_a_fork(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "P4")
    facts.update_run(connection, run, policy=json.dumps(go_explore.as_noted(all_off()) | {"keep_rule": keep.NESTED_ITEMS}))
    with pytest.raises(SystemExit, match="another rule"):
        go_explore.pin_policy(connection, run, all_off())
    assert keep.rule_of(facts.policy(connection, run)) == keep.NESTED_ITEMS  # what replays it, for a fork too


@pytest.mark.parametrize("noted, refusal", [({}, "every save none beats"), ({"one_per_place": False, "records": True}, "every save none beats"),
                                            ({"one_per_place": True, "records": False}, "--one-per-place on"),
                                            ({"one_per_place": True, "records": True}, "every save none beats")])
def test_a_run_pinned_before_the_dec_19_keep_rule_is_refused_before_its_replay(tmp_path, noted, refusal):
    """Runs before Dec 19 kept every unbeaten save, and record saves: only their own code replays them (Josh, Dec 21). OR3
    kept a place's healthiest save (one_per_place, no records): it still replays (keep.rule_of), but no chunk goes on."""
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "test")
    policy = go_explore.policy_of(go_explore.parse_arguments(["test"])[0])
    old = {k: v for k, v in go_explore.as_noted(policy).items() if k != "keep_rule"} | noted
    facts.update_run(connection, run, policy=json.dumps(old))
    with pytest.raises(SystemExit, match=refusal):
        go_explore.check_policy(connection, run, policy)
    facts.update_run(connection, run, policy=None)
    go_explore.pin_policy(connection, run, policy)
    go_explore.pin_policy(connection, run, policy)


@pytest.mark.parametrize("deleted, off, on", [
    *((name, False, True) for name in ("moving_records", "rarity_scorecard", "pair_fresh", "thin_interior", "place_tries")),
    ("pair_power", None, 2.0), ("keep_by", "productive", "health")])
def test_a_run_pinned_with_a_deleted_option_on_is_refused_by_name(tmp_path, deleted, off, on):
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "test")
    policy = all_off()
    facts.update_run(connection, run, policy=json.dumps(go_explore.as_noted(policy) | {deleted: off}))
    go_explore.pin_policy(connection, run, policy)
    facts.update_run(connection, run, policy=json.dumps(go_explore.as_noted(policy) | {deleted: on}))
    with pytest.raises(SystemExit, match=f"--{deleted.replace('_', '-')} on, which this code no longer has"):
        go_explore.pin_policy(connection, run, policy)


def test_an_import_keeps_saves_by_the_runs_rule(tmp_path):
    """A replay keeps saves by the policy's rule (replay.replayed). An import (go_explore.imported) offered its saves by the
    default rule before the run's rule was set, and diverged (F2's import, Dec 20)."""
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "a run")
    policy = dataclasses.replace(all_off(), keep_rule=keep.HEALTHIEST)
    go_explore.pin_policy(connection, run, policy)
    archive = go_explore.new_archive(connection, run, policy)
    assert archive.keep_rule == keep.HEALTHIEST


def test_a_game_paused_by_select_is_soon_seen_as_played():
    """Zelda pauses on SELECT, and START does nothing there: nine tenths of the frames of tries from an old Zelda archive
    went to waiting such pauses out. A press still held from the try isn't a new one, so SELECT may take a second round."""
    from controls import button_mask
    from listening import PROBE_FRAMES, beaten
    HELD, PAUSED, CLOCK = 0, 1, 2

    class Paused:
        """A game whose state is its memory: SELECT, newly pressed, pauses it or lets it go on."""
        def __init__(self, held):
            self.now = np.zeros(100, np.uint8)
            self.now[[HELD, PAUSED]] = held, 1

        def run(self, buttons, frames, **_):
            select = bool(buttons & button_mask("SELECT"))
            self.now[PAUSED] ^= select and not self.now[HELD]
            self.now[HELD] = select
            if not self.now[PAUSED]:
                self.now[CLOCK:] += 1

        def save(self):
            return self.now.tobytes()

        def load(self, state):
            self.now = np.frombuffer(state, np.uint8).copy()

        def memory(self):
            return self.now

        def scroll(self, state):
            return 0, 0
    for held in (False, True):
        game = Paused(held)
        won, frames = beaten(game, game.save())
        assert not won and PROBE_FRAMES < frames < 12 * PROBE_FRAMES
