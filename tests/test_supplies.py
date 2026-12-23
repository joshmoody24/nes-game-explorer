"""Which bytes are supplies (supplies.Evidence): what the answers add up to, where moments come from, what real saves say, and
hoard.learn leaving junk out."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import numpy as np
import pytest

import facts
import hoard
import states
import supplies
from explorers import Settings
from supplies import ALONE, LESS_IS, QUESTIONS, Evidence

NOTHING = [*[ALONE[False]] * (len(QUESTIONS) - 1), LESS_IS["the same"]]


def says(**answers):
    return [answers.get(question.replace(" ", "_"), nothing) for question, nothing in zip(QUESTIONS, NOTHING)]


FIRED, HURT = says(B=ALONE[True]), says(less_of_it=LESS_IS["worse"])


@pytest.mark.parametrize("judgings, verdict", [
    ([[FIRED] * 24], "proven"), ([[HURT] * 24], "proven"), ([[NOTHING] * 24], "junk"),
    ([[]], "can't tell"),  # never seen falling
    ([[FIRED] * 4], "can't tell"), ([[FIRED] * 4] * 2, "proven"),  # answers add up
    ([[HURT] * 24, [], [NOTHING] * 12], "proven"),  # one judging that finds little drops nothing
    ([[NOTHING] * 24] * 4 + [[HURT] * 24], "proven")])  # junk the run comes to need
def test_a_bytes_answers_add_up_to_a_verdict(judgings, verdict):
    evidence = Evidence()
    for k, answered in enumerate(judgings):
        junk, _ = evidence.judge(2 ** k, [5], lambda listed: {5: answered})
    assert evidence.verdict(5) == verdict and junk == ({5} if verdict == "junk" else set())


def test_a_byte_is_asked_again_once_the_archive_has_made_twice_the_saves():
    evidence, asked = Evidence(), []
    for made in (100, 150, 199, 200, 399, 400):
        evidence.judge(made, [5], lambda listed: asked.append(made) or {b: [NOTHING] for b in listed})
    assert asked == [100, 200, 400]


class Archive:
    """One live save fired from its parent, which holds one more of byte 0x1079."""

    def __init__(self, emulator, parent, buttons):
        self.kept, self.parents, self.buttons = [parent, played(emulator, parent, buttons)], [-1, 0], buttons
        self.active = type("Column", (), {"view": lambda _: np.ones(2, bool)})()
        self.states = type("Store", (), {"live": lambda _, i: True})()

    def state(self, i):
        return self.kept[i]

    def pressed_since_parent(self, i):
        return self.buttons


def played(emulator, state, buttons):
    emulator.load(state)
    for button in buttons:
        emulator.run(supplies.PRESSES[button], supplies.FRAMES_PER_STEP)
    return emulator.save()


MISSILES, ENERGY = 4217, 263


@pytest.fixture
def armed(monkeypatch):
    """The emulator, settings, and an archive of a save with missiles selected and the save a shot later."""
    import explorers
    import workers
    monkeypatch.setattr(supplies, "TRIES", 40)
    emulator = workers.emulator()
    state = open("cache/kraid-honest-farmed.state", "rb").read()
    wait, shoot, select = 0, 2, 4  # controls.actions: no direction held, with nothing, B, SELECT
    return emulator, explorers.Settings(player_bytes="782,781"), Archive(emulator, state, bytes([wait] * 5 + [select] * 2 + [wait] * 5 + [shoot] * 2 + [wait] * 5))


def test_a_moment_is_the_step_before_the_byte_fell(armed):
    emulator, _, archive = armed
    found, amounts, _ = supplies.moments(emulator, archive, [MISSILES], np.random.default_rng(0), map)
    assert found[MISSILES]
    for moment in found[MISSILES]:
        after = played(emulator, moment.state, moment.buttons[:1])
        assert emulator.view(moment.state)[MISSILES] == moment.held > emulator.view(after)[MISSILES]


def test_missiles_are_a_supply_though_only_one_line_ever_fired_them(armed):
    emulator, settings, archive = armed
    evidence = Evidence()
    evidence.judge(1, [MISSILES], supplies.supply_test(emulator, settings, archive, np.random.default_rng(0), map))
    assert evidence.verdict(MISSILES) == "proven"


def test_the_answers_are_the_same_on_a_process_pool(armed):
    import workers
    emulator, settings, archive = armed
    test = lambda map_: supplies.supply_test(emulator, settings, archive, np.random.default_rng(3), map_)([MISSILES, ENERGY])
    with workers.pool(2) as pool:
        assert test(pool.map) == test(map)


def test_the_buttons_since_a_parent_are_the_ones_pressed_after_its_route():
    from routes import ROOT, Routes
    routes = Routes()
    first = routes.add(ROOT, b"ab")
    second = routes.add(first, b"cd")
    assert routes.since(second, first) == b"cd" and routes.since(second, second) == b""
    assert routes.since(first, second) == b""  # no route on from it: unknown


@pytest.mark.parametrize("together, listed, junk, left", [
    (True, ("1",), {1}, ()),  # bytes 1 and 2 move together: one stands for both, and both go
    (False, ("1", "2"), {2}, ("1",))])
def test_junk_leaves_the_learned_list_and_its_twin_with_it(together, listed, junk, left):
    base = np.full(4, 50, np.uint8)
    tally = hoard.new_tally(base)
    for room in range(300):
        hoard.count(tally, base, base, ("room", room, 0))
    for room in range(20):
        for step, fell in enumerate([[1, 2]] if together else [[1], [2]]):
            spent = base.copy()
            spent[fell] = 49 if room % 4 else 51
            hoard.count(tally, base, spent, ("room", room + step, 0))
    assert hoard.learn(tally, (), False) == listed
    assert hoard.learn(tally, (), False, junk=junk) == hoard.learn(tally, junk, False, junk=junk) == left  # junk outranks the run having acquired it


@pytest.mark.parametrize("proven_stays, up, answered, left", [
    (True, 200, [FIRED] * 24, "1"), (True, 200, [], ""), (True, 200, [NOTHING] * 24, ""), (False, 200, [FIRED] * 24, ""),
    (True, 198, [], "1"), (True, 198, [NOTHING] * 24, ""), (False, 198, [], "")])
def test_what_trying_a_supply_says_outranks_its_counts_and_doubt_goes_by_them(monkeypatch, proven_stays, up, answered, left):
    import go_explore
    import workers
    from archive import Archive
    emulator, connection = workers.emulator(), facts.connect(":memory:")
    size, rooms = len(emulator.memory()), [("room", x, 0) for x in range(3)]
    archive = Archive(states=states.Store(connection), run=1)
    archive.tally = hoard.new_tally(np.zeros(size, np.uint8)) | {"steps": 10_000, "away": dict.fromkeys(rooms, np.ones(size, bool))}
    archive.tally["up"][1], archive.tally["down"][1], archive.tally["small"][1] = up, 199, up + 199
    monkeypatch.setattr(supplies, "supply_test", lambda *_: lambda asked: dict.fromkeys(asked, answered))
    explorers = SimpleNamespace(spare=lambda: ThreadPoolExecutor(1), relearned=lambda *_: None)
    relearn = lambda **options: go_explore.relearn_keep(archive, Settings(), explorers, emulator, set(), [], set(), (), False, proven_stays=proven_stays, **options)
    relearn()
    assert archive.hoard_list == left
    relearn(proven_health=True)
    assert archive.hoard_list == left + hoard.PROVEN * bool(left and archive.supply_verdicts.proven())


@pytest.mark.parametrize("moved, must_prove, verdict", [
    ((100, 2), {5}, "proven"),  # refilled now and then
    ((100, 90), {5}, "junk"),  # a position, a flag, a shot: it comes back as readily as it goes
    ((100, 90), None, "proven"),  # switched off
    ((0, 90), (), "can't tell"),  # what goes up and stays isn't junk for rising
    ((90, 0), (), "proven"),  # a supply that only refills were kept of so far
    ((97, 306), (), "junk")])  # Zelda's pause flag, when kept saves had only seen it set
def test_a_byte_tries_raise_as_readily_as_they_lower_is_no_supply(monkeypatch, moved, must_prove, verdict):
    monkeypatch.setattr(supplies, "moments", lambda *_: ({5: [None] * (24 if moved[0] else 0)}, {5: (0, 9)}, {5: moved}))
    monkeypatch.setattr(supplies, "answers", lambda settings, asked: FIRED)
    emulator = SimpleNamespace(state_offsets=lambda _: [0])
    evidence = Evidence()
    evidence.judge(1, [5], supplies.supply_test(emulator, None, None, None, map, must_prove))
    assert evidence.verdict(5) == verdict


def test_gear_probes_come_out_the_same_on_a_process_pool_as_in_this_process():
    """They run on a pool (Explorers.spare); in the main process they ran amid the run's own worker globals, which alone() keeps out."""
    import explorers
    import workers
    sites = [open(f"cache/{name}.state", "rb").read() for name in ("col11-bottom", "after-kraid-honest")]
    ends = supplies.paired_outcomes(workers.emulator(), explorers.Settings(), sites, str(ENERGY), map)
    with workers.pool(2) as pool:
        assert supplies.paired_outcomes(workers.emulator(), explorers.Settings(), sites, str(ENERGY), pool.map) == ends
    assert any(held != without for held, without in ends)


def test_a_probe_try_plays_the_same_though_nobody_reads_its_pickups(monkeypatch):
    """A probe's steps are judged for pickups only when the game idles (explorers.PickupsUnread): its buttons, START
    among them, and what it kept are those of a try judged step by step."""
    import dataclasses
    import explorers
    import workers
    from controls import actions
    from shared_places import Known
    emulator, settings, start = workers.emulator(), explorers.Settings(steps_per_segment=150), len(actions(True)) - 1
    monkeypatch.setattr(explorers, "GAME", dataclasses.replace(explorers.GAME, idle_steps=2))  # these saves never idle for long
    pressed_start = saved = 0
    for name in ("after-kraid-honest", "col11-bottom"):
        state = open(f"cache/{name}.state", "rb").read()
        for seed in range(6):
            def tried(**read):
                return supplies.alone(explorers, lambda: explorers.explore(
                    emulator, np.random.default_rng(seed), settings, Known(), 0, state, 0, explorers.place_of_state(emulator, state, settings),
                    emulator.scroll(state), **read))
            full, unread = tried(), tried(pickups=explorers.PickupsUnread)
            assert unread.actions == full.actions and unread.candidates == full.candidates and unread.died == full.died
            saved += full.frames - unread.frames
            pressed_start += start in full.actions
    assert pressed_start and saved > 0  # a game idled, and probes were skipped
