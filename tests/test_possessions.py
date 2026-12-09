"""
--possessions: an item set says what a save owns. The game's own pickup log (a pointer byte and slots filled in
address order) leaves the item list, and a counter splits the map only when it doubles (hoard.possessions,
places.owned). The made-up game here keeps Metroid's layout only to make the numbers familiar: tanks, items (bits),
room for missiles, then a log pointer and its two-byte slots.
"""
import numpy as np
import pytest

import hoard
from explorers import NOTHING_SEEN, Settings, brings, item_part, seeing
from places import owned, projected, projected_room, read

TANKS, GEAR, MISSILES, ROOM, POINTER = 4215, 4216, 4217, 4218, 4230
MORPH, BOMBS, LONG_BEAM, HIGH_JUMP = 16, 1, 4, 2
START = np.zeros(5000, np.int64)
ITEMS = [TANKS, GEAR, ROOM, *range(POINTER, POINTER + 40)]  # all but the ammo


def gear(bit):
    return lambda memory: {GEAR: memory[GEAR] | bit}


def missiles(memory):
    return {MISSILES: memory[ROOM] + 5, ROOM: memory[ROOM] + 5}


def tank(memory):
    return {TANKS: memory[TANKS] + 1}


class Play:
    """Lineages of one run picking things up: each pickup writes its bytes and logs its id in the next free slot pair,
    and the run notes a freeze of the values new to it (explorers.brings), as go_explore.confirm_acquisitions does."""

    def __init__(self, logs=True, start=START, doubling=True):
        self.logs, self.start, self.doubling, self.seen, self.freezes = logs, start, doubling, {}, []

    def lineage(self, *pickups):
        """The memory of a save after pickups [(what it gives, its id)], in order, from the run's start."""
        memory = self.start.copy()
        for gives, name in pickups:
            written = gives(memory)
            if self.logs:
                end = POINTER + int(memory[POINTER]) + 2
                written |= {POINTER: memory[POINTER] + 2, end - 1: name, end: 30 + name % 7}
            for byte, value in written.items():
                memory[byte] = value
            new = {b: int(v) for b, v in written.items() if brings(v, self.seen.get(b, NOTHING_SEEN))}
            self.seen |= {b: seeing(self.seen.get(b, NOTHING_SEEN), v) for b, v in written.items()}
            self.freezes += [new] if new else []
        return memory

    def item_list(self):
        """As hoard.possessions gives it, of the bytes hoard.item_bytes would list: raised in a pickup, and no ammo."""
        return hoard.possessions([b for b in ITEMS if any(b in f for f in self.freezes)], self.freezes, self.start, self.doubling)

    def item_set(self, memory):
        listed = self.item_list()
        return item_part(memory, Settings(item_bytes=",".join(f"{b}=0" + (f"/{step}" if step else "") for b, step in listed.items())))


MORPH_BALL, FIRST_MISSILES, SECOND_MISSILES, THIRD_MISSILES = (gear(MORPH), 78), (missiles, 75), (missiles, 39), (missiles, 149)
A_TANK, THE_BOMBS = (tank, 130), (gear(BOMBS), 37)


def test_a_pointer_and_its_slots_filled_in_address_order_are_a_pickup_log():
    play = Play()
    play.lineage(MORPH_BALL)
    assert hoard.pickup_log(play.freezes, START) == set()  # one entry: GAME.log_entries wants two
    play.lineage(MORPH_BALL, FIRST_MISSILES)
    assert hoard.pickup_log(play.freezes, START) == set(range(POINTER, POINTER + 5))
    play.lineage(MORPH_BALL, FIRST_MISSILES, SECOND_MISSILES, A_TANK, THE_BOMBS)
    assert hoard.pickup_log(play.freezes, START) == set(range(POINTER, POINTER + 11))
    assert play.item_list() == {TANKS: 0, GEAR: 0, ROOM: 5}


def test_a_run_that_starts_with_pickups_made_counts_entries_from_where_the_log_stood():
    start = Play().lineage(MORPH_BALL)
    play = Play(start=start)
    play.lineage(FIRST_MISSILES)
    assert hoard.pickup_log(play.freezes, start) == set()
    bombs = play.lineage(FIRST_MISSILES, THE_BOMBS)
    assert hoard.pickup_log(play.freezes, start) == set(range(POINTER, POINTER + 7))
    assert play.item_set(bombs) == (("items", (GEAR, 17), (ROOM, 5)),)


def test_the_log_metroid_wrote_in_gen17_is_found_and_nothing_else():
    freezes = [{506: 255, 4216: 16, 4230: 2, 4231: 78, 4232: 16}, {4217: 5, 4218: 5, 4230: 4, 4233: 75, 4234: 38}, {4233: 78},
               {4217: 10, 4218: 10, 4230: 6, 4235: 75, 4236: 38}, {4215: 1, 4230: 8, 4237: 39, 4238: 35}, {4233: 39, 4234: 35},
               {4216: 17, 4230: 10, 4239: 37, 4240: 3}, {4230: 12, 4241: 39, 4242: 35}, {4218: 15, 4241: 149},
               {4230: 14, 4243: 149, 4244: 36}, {4218: 20, 4230: 18, 4247: 53, 4248: 37}]
    assert hoard.pickup_log(freezes, START) == set(range(4230, 4249))
    assert hoard.possessions([4215, 4216, 4218, 4230, 4231, 4232, 4234, 4237, 4238], freezes, START, True) == {4215: 0, 4216: 0, 4218: 5}


def test_gear_bits_and_counters_are_no_pickup_log():
    play = Play(logs=False)
    play.lineage(MORPH_BALL, THE_BOMBS, (gear(LONG_BEAM), 0), (gear(HIGH_JUMP), 0))
    play.lineage(*[FIRST_MISSILES] * 8)
    play.lineage(*[A_TANK] * 6)
    assert hoard.pickup_log(play.freezes, START) == set()
    assert play.item_list() == {TANKS: 1, GEAR: 0, ROOM: 5}


@pytest.mark.parametrize("pickups", [
    (MORPH_BALL, FIRST_MISSILES, (gear(LONG_BEAM), 40), THE_BOMBS),  # 4216 = 20 as the log reaches 4236 = 4216 + 20
    (MORPH_BALL, THE_BOMBS, FIRST_MISSILES, A_TANK),
    (MORPH_BALL, A_TANK, A_TANK, THE_BOMBS, FIRST_MISSILES)])
def test_a_byte_that_happens_to_point_at_a_slot_is_no_pointer(pickups):
    play = Play()
    play.lineage(*pickups)
    assert hoard.pickup_log(play.freezes, START) == set(range(POINTER, POINTER + 2 * len(pickups) + 1))


def test_gear_values_that_point_at_slot_ends_across_lineages_are_no_pointer():
    """Bombs and High Jump leave the gear byte at 19; another lineage's Long Beam leaves it at 20 = where the log's third
    entry ends, and its High Jump at 22 = where the fourth ends. Entries counted from any earlier value made the gear byte
    a pointer, and 4216 to 4238 left the item list, room for missiles with them. A log grows from where it stood."""
    play = Play()
    play.lineage(MORPH_BALL, THE_BOMBS, (gear(HIGH_JUMP), 41))
    play.lineage(MORPH_BALL, FIRST_MISSILES, (gear(LONG_BEAM), 40), (gear(HIGH_JUMP), 41))
    assert hoard.pickup_log(play.freezes, START) == set(range(POINTER, POINTER + 9))
    assert play.item_list() == {GEAR: 0, ROOM: 0}


def test_a_byte_that_left_with_the_log_stays_out():
    play = Play()
    orders = [(MORPH_BALL, FIRST_MISSILES, A_TANK), (MORPH_BALL, A_TANK, THE_BOMBS, FIRST_MISSILES), (MORPH_BALL, SECOND_MISSILES, FIRST_MISSILES, THIRD_MISSILES)]
    for pickups in orders:
        play.lineage(*pickups)
    logs = [hoard.pickup_log(play.freezes[:k], START) for k in range(len(play.freezes) + 1)]
    assert logs[-1] and all(earlier <= later for earlier, later in zip(logs, logs[1:]))


def test_a_counter_splits_the_map_only_when_it_doubles():
    assert hoard.counter_step({5, 10, 15}) == 5 and hoard.counter_step({1, 2, 3}) == 1 and hoard.counter_step({5, 10, 20, 40}) == 5
    assert [owned(v, 5) for v in (0, 5, 10, 15, 20, 25, 35, 40, 45)] == [0, 5, 10, 10, 20, 20, 20, 40, 40]
    assert [owned(v, 1) for v in range(9)] == [0, 1, 2, 2, 4, 4, 4, 4, 8]
    assert [owned(v, 0) for v in (0, 16, 17, 255)] == [0, 16, 17, 255]


def test_one_value_or_bits_of_one_byte_split_as_before():
    assert hoard.counter_step({5}) == 0 and hoard.counter_step(set()) == 0
    assert hoard.counter_step({MORPH, MORPH | BOMBS}) == 0  # the naive rule (any two values) made the Bombs the Morph Ball's map
    assert hoard.counter_step({MORPH, MORPH | BOMBS, MORPH | LONG_BEAM, MORPH | BOMBS | LONG_BEAM}) == 0
    assert hoard.counter_step({BOMBS, MORPH | BOMBS}) == 0  # 1 and 17: every value is a multiple of 1, but 2 was never seen


def test_a_counters_step_once_set_stays_whatever_is_raised_above_it():
    """Places are folded by the step (15 stored as 10) and can't be unfolded: a value that fits no count (12, 7) leaves
    the step as it is. Only a value below every one raised before can change it, which a count from nothing never has."""
    seen = [5, 10, 15, 12, 40, 7, 20]
    assert [hoard.counter_step(set(seen[:k])) for k in range(len(seen) + 1)] == [0, 0, 5, 5, 5, 5, 5, 5]
    assert hoard.counter_step({3, 5, 10}) == 0 and hoard.counter_step({3, 5, 6, 10}) == 3
    assert hoard.counter_step({16 | 8, 16 | 32, 16}) == 0  # 24 and 48 are items beside the Morph Ball, not a count of 24


def test_bombs_never_share_the_morph_balls_map():
    play = Play()
    ball = play.lineage(MORPH_BALL, FIRST_MISSILES)
    bombs = play.lineage(MORPH_BALL, FIRST_MISSILES, THE_BOMBS)
    assert play.item_set(ball) == (("items", (GEAR, 16), (ROOM, 5)),)
    assert play.item_set(bombs) == (("items", (GEAR, 17), (ROOM, 5)),)


def test_missiles_bucket_by_doubling():
    play = Play()
    held = [play.lineage(MORPH_BALL, *[FIRST_MISSILES] * count) for count in (1, 2, 3, 4, 8)]
    assert [dict(play.item_set(memory)[0][1:])[ROOM] for memory in held] == [5, 10, 10, 20, 40]


def test_without_doubling_the_log_still_leaves_and_every_count_is_its_own_map():
    play = Play(doubling=False)
    held = [play.lineage(MORPH_BALL, *[FIRST_MISSILES] * count) for count in (1, 2, 3, 4)]
    assert play.item_list() == {GEAR: 0, ROOM: 0}
    assert [play.item_set(memory) for memory in held] == [(("items", (GEAR, 16), (ROOM, room)),) for room in (5, 10, 15, 20)]
    one = play.lineage(MORPH_BALL, FIRST_MISSILES, A_TANK)
    other = play.lineage(MORPH_BALL, A_TANK, FIRST_MISSILES)
    assert not np.array_equal(one, other) and play.item_set(one) == play.item_set(other)


def test_the_same_possessions_picked_up_in_another_order_are_one_place():
    play = Play()
    one = play.lineage(MORPH_BALL, FIRST_MISSILES, A_TANK, THE_BOMBS, SECOND_MISSILES)
    other = play.lineage(MORPH_BALL, SECOND_MISSILES, THE_BOMBS, FIRST_MISSILES, A_TANK)
    assert not np.array_equal(one, other)  # the logs differ
    assert play.item_set(one) == play.item_set(other) == (("items", (TANKS, 1), (GEAR, 17), (ROOM, 10)),)
    everything = Settings(item_bytes=",".join(f"{b}=0" for b in ITEMS))  # as without --possessions: two places
    assert item_part(one, everything) != item_part(other, everything)


def test_places_spelled_with_the_log_or_a_raw_count_join_the_ones_spelled_without():
    """A rebuild and a compaction project every place onto the current item list (places.projected): a place spelled
    while the log's bytes were item bytes, or before its counter was known as one, becomes the place a find is spelled
    as now, and projecting it again changes nothing."""
    play = Play()
    memory = play.lineage(MORPH_BALL, FIRST_MISSILES, SECOND_MISSILES, THIRD_MISSILES)
    now = play.item_list()
    old = item_part(memory, Settings(item_bytes=",".join(f"{b}=0" for b in ITEMS)))[0]
    assert (POINTER, 8) in old and (ROOM, 15) in old
    new = play.item_set(memory)[0]
    assert new == ("items", (GEAR, 16), (ROOM, 10))
    place, room, record = ("scroll", 1, 2, 3, 4, old), ("room", 1, 2, old), ("record", ("room", 1, 2, old), 1035, 7)
    assert projected(place, now) == read(repr(place), now) == ("scroll", 1, 2, 3, 4, new) == projected(projected(place, now), now)
    assert projected_room(room, now) == ("room", 1, 2, new)
    assert projected(record, now) == ("record", ("room", 1, 2, new), 1035, 7)


def chain_world(tmp_path, settings):
    """A run that picked up room for 5 missiles, and its chain archive: (facts, run, archive)."""
    import pickle
    import zlib
    import chain
    import facts
    from test_chain import tally_with_gained
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "possessions test", settings=settings)
    with c:
        c.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (run, zlib.compress(pickle.dumps(tally_with_gained([ROOM, *range(POINTER, POINTER + 5)], size=4300)))))
        c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, 3, ?, 5, 0)", (run, ROOM))
    return c, run, chain.Step(c, run, 1, {"start_state": "cache/power-on.state"}, ".", "t/s00", 0).new_archive("4217=5")


def pickup(c, run, value, at):
    with c:
        c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 1, 9, ?, ?, ?)", (run, ROOM, value, at))


@pytest.mark.parametrize("settings, step", [({"flags": ["--workers", "2", "--possessions", "--doubling"]}, 5), ({"flags": ["--possessions"]}, 0)])
def test_the_runs_facts_say_how_its_places_are_spelled(tmp_path, settings, step):
    """In its settings' go_explore flags (run.py's; go_explore's own for a run it makes: spelling_flags): whoever reads
    the run's places, a chain step and a tool run by hand included, reads the choices there and not in its own
    environment. --possessions drops the pickup log; counters get a step only with --doubling as well."""
    import go_explore
    c, run, archive = chain_world(tmp_path, settings)
    pickup(c, run, 10, 100)
    with c:
        c.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 1, ?, ?, ?, ?)",
                      [(run, row, b, v, at) for row, at, raised in ((3, 0, {POINTER: 2, POINTER + 1: 7, POINTER + 2: 8}), (9, 100, {POINTER: 4, POINTER + 3: 7, POINTER + 4: 9}))
                       for b, v in raised.items()])
    assert go_explore.item_list(c, run) == go_explore.item_list(c, archive) == {ROOM: step}


@pytest.mark.parametrize("started, later, step", [([], {"possessions": True, "doubling": True}, 0), (["--possessions", "--doubling"], {"possessions": False, "doubling": False}, 5)])
def test_a_chain_archive_spells_as_its_run_whatever_its_explorer_was_started_with(tmp_path, started, later, step):
    """The archive's explorer notes its own arguments in the archive's settings at its first start, and its command
    line carries settings.json's flags of that day: a switch added after the run started (run.py says IGNORED) was the
    archive's from then on, run and archive spelling places differently for good."""
    import go_explore
    c, run, archive = chain_world(tmp_path, {"flags": started})
    facts_module().update_run(c, archive, settings={"workers": 16, **later})
    pickup(c, run, 10, 100)
    assert go_explore.item_list(c, run) == go_explore.item_list(c, archive) == {ROOM: step}


def test_a_run_go_explore_makes_notes_its_switches_as_run_py_does():
    import go_explore
    from types import SimpleNamespace
    assert go_explore.spelling_flags(SimpleNamespace(possessions=True, doubling=False)) == ["--possessions"]
    assert go_explore.spelling_flags(SimpleNamespace(possessions=True, doubling=True)) == ["--possessions", "--doubling"]
    assert go_explore.spelling_flags(SimpleNamespace(possessions=False, doubling=False)) == []


def test_a_run_started_without_possessions_spells_as_before(tmp_path):
    import go_explore
    c, run, archive = chain_world(tmp_path, {"flags": ["--workers", "2"]})
    pickup(c, run, 10, 100)
    assert go_explore.item_list(c, run) == go_explore.item_list(c, archive) == {ROOM: 0}


def test_a_chain_archive_counts_a_byte_as_its_run_does(tmp_path):
    """The archive saw the second pickup first. Were the byte a counter there and not yet in its run, a save with room for
    15 would join the run filed under 10."""
    import go_explore
    c, run, archive = chain_world(tmp_path, {"flags": ["--possessions", "--doubling"]})
    pickup(c, archive, 10, 100)
    assert go_explore.item_list(c, run) == go_explore.item_list(c, archive) == {ROOM: 0}
    pickup(c, run, 10, 200)
    assert go_explore.item_list(c, run) == go_explore.item_list(c, archive) == {ROOM: 5}


def copied(c, source, **fields):
    """A run that starts from source's facts (a fork-bench snapshot, a fork): its tally and pickups, and source as parent."""
    run = facts_module().new_run(c, "possessions fork test", parent_run=source, **fields)
    with c:
        c.execute("INSERT INTO tallies (run, at_frames, tally) SELECT ?, at_frames, tally FROM tallies WHERE run = ?", (run, source))
        c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) SELECT ?, chunk, row, byte, value, at_frames FROM acquisitions WHERE run = ?", (run, source))
    return run


def facts_module():
    import facts
    return facts


def logged_and_counted(c, run):
    """The run's pickups show a log (two entries) and a counter (5, 10)."""
    pickup(c, run, 10, 100)
    with c:
        c.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 1, ?, ?, ?, ?)",
                      [(run, row, b, v, at) for row, at, raised in ((3, 0, {POINTER: 2, POINTER + 1: 7, POINTER + 2: 8}), (9, 100, {POINTER: 4, POINTER + 3: 7, POINTER + 4: 9}))
                       for b, v in raised.items()])


def test_a_fork_spells_places_by_its_own_switches_and_a_run_without_settings_by_its_parents(tmp_path):
    """Two arms of a fork race from one snapshot must be able to differ: a fork's own settings decide. A snapshot and a
    chain's archive have none: they are their run's places, spelled its way."""
    import forkbench
    import go_explore
    everything = dict.fromkeys([ROOM, *range(POINTER, POINTER + 5)], 0)
    c, on, archive = chain_world(tmp_path, {"flags": ["--possessions", "--doubling"]})
    logged_and_counted(c, on)
    snapshot = copied(c, on)
    assert go_explore.item_list(c, snapshot) == go_explore.item_list(c, archive) == go_explore.item_list(c, on) == {ROOM: 5}
    assert go_explore.item_list(c, copied(c, snapshot, settings={"flags": ["--workers", "2"]})) == everything
    assert go_explore.item_list(c, copied(c, snapshot, settings={"flags": ["--possessions"]})) == {ROOM: 0}
    off = facts_module().new_run(c, "a run without the switches", settings={"flags": []})
    with c:
        c.execute("INSERT INTO tallies (run, at_frames, tally) SELECT ?, at_frames, tally FROM tallies WHERE run = ?", (off, on))
        c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) SELECT ?, chunk, row, byte, value, at_frames FROM acquisitions WHERE run = ?", (off, on))
    assert go_explore.item_list(c, off) == everything
    assert go_explore.item_list(c, copied(c, copied(c, off), settings={"flags": ["--possessions", "--doubling"]})) == {ROOM: 5}
    # forkbench notes a fork's own flags when it makes its run, before the fork's go_explore starts.
    fork = forkbench.fork_run(c, "t", {"run": copied(c, off), "source": "t"}, "possessions", ["--possessions"], 1, None)
    assert facts_module().spelling(c, fork) == ["--possessions"]
    plain = forkbench.fork_run(c, "t", {"run": snapshot, "source": "t"}, "plain", [], 1, None)
    assert facts_module().spelling(c, plain) == []
    # ... every flag its go_explore gets: the bench's too.
    bench = forkbench.fork_run(c, "t", {"run": snapshot, "source": "t", "flags": "--possessions --keep-saves 5"}, "doubling", ["--doubling"], 1, None)
    assert facts_module().spelling(c, bench) == ["--possessions", "--doubling"]


def test_an_explorer_started_with_other_switches_than_its_runs_is_refused(tmp_path):
    """A run row made with a parent and no flags (a race arm resumed from exported saves) follows its parent: the arm's
    own --possessions was ignored without a word, and the arm raced spelled as its seeds. Places spelled two ways never
    meet, so the explorer refuses to start; whoever makes the arm's row notes the arm's flags in it."""
    import go_explore
    from types import SimpleNamespace
    c = facts_module().connect(tmp_path / "facts.sqlite")
    seeds = facts_module().new_run(c, "exported saves", settings={"flags": []})
    arm = facts_module().new_run(c, "an arm", parent_run=seeds)
    args = SimpleNamespace(possessions=True, doubling=False)
    refusal = go_explore.spelling_refusal(c, arm, args)
    assert refusal and "--possessions" in refusal and f"run {arm}" in refusal, refusal
    assert go_explore.spelling_refusal(c, arm, SimpleNamespace(possessions=False, doubling=False)) is None
    told = facts_module().new_arm(c, "an arm with its flags", "arm", seeds, ["--workers", "2", "--possessions"])
    assert go_explore.spelling_refusal(c, told, args) is None and facts_module().run_row(c, told)["parent_run"] == seeds


def test_a_run_from_before_flags_were_noted_spells_as_its_explorer_was_started(tmp_path):
    """Its settings are go_explore's arguments ({"possessions": true}) with no "flags": read as no switch at all, a run
    started with --possessions was spelled plain without a word."""
    import go_explore
    from types import SimpleNamespace
    c = facts_module().connect(tmp_path / "facts.sqlite")
    old = facts_module().new_run(c, "noted the old way", settings={"workers": 16, "possessions": True, "doubling": False})
    assert facts_module().spelling(c, old) == ["--possessions"]
    assert go_explore.spelling_refusal(c, old, SimpleNamespace(possessions=True, doubling=False)) is None
    assert go_explore.spelling_refusal(c, old, SimpleNamespace(possessions=False, doubling=False))
    archive = facts_module().new_run(c, "its chain archive", parent_run=old, settings={"workers": 2, "possessions": False})
    assert facts_module().spelling(c, archive) == ["--possessions"]  # an archive spells as its run, whatever its explorer was started with
