"""Which bytes are supplies (supplies.Evidence): what the answers add up to, where moments come from, what real saves say, and
hoard.learn leaving junk out."""
import contextlib
import pickle
import zlib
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
        junk, asked, _ = evidence.judge(2 ** k, [5], lambda listed: {5: answered})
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
    found, amounts, _ = supplies.played(supplies.moments(emulator, archive, [MISSILES], np.random.default_rng(0)), map)
    assert found[MISSILES]
    for moment in found[MISSILES]:
        after = played(emulator, moment.state, moment.buttons[:1])
        assert emulator.view(moment.state)[MISSILES] == moment.held > emulator.view(after)[MISSILES]


def test_only_tries_at_even_odds_are_counted_as_moves(armed):
    emulator, _, archive = armed
    at = int(emulator.state_offsets([MISSILES])[0])
    archive.kept[1] = archive.kept[0][:at] + bytes([archive.kept[0][at] - 1]) + archive.kept[0][at + 1:]
    question = supplies.moments(emulator, archive, [MISSILES], np.random.default_rng(0))
    _, plays = next(question)
    assert len(plays) == 1 + supplies.TRIES  # the save that holds less than its parent, played again, comes first
    with pytest.raises(StopIteration) as end:
        question.send([({0: "a moment"}, {0})] * len(plays))
    found, _, moved = end.value.value
    assert found[MISSILES] == ["a moment"] * (1 + supplies.MOMENTS) and moved == {MISSILES: (supplies.TRIES, supplies.TRIES)}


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
    assert hoard.learn(tally, ()) == listed
    assert hoard.learn(tally, (), junk=junk) == hoard.learn(tally, junk, junk=junk) == left  # junk outranks the run having acquired it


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


def test_a_supply_that_turns_out_to_be_junk_loses_its_mark(monkeypatch):
    import go_explore
    import workers
    from archive import Archive
    emulator = workers.emulator()
    archive = Archive(states=states.Store(None), hoard_list="1,2", tally=hoard.new_tally(np.zeros(len(emulator.memory()), np.uint8)) | {"steps": 1})
    monkeypatch.setattr(hoard, "hoard_list", lambda *_, **__: "1,2")
    monkeypatch.setattr(hoard, "learn", lambda *_, **__: ("1", "2"))
    explorers = SimpleNamespace(spare=lambda: ThreadPoolExecutor(1), relearned=lambda *_: None)
    lists = []
    for made, answered in ((1, FIRED), (2, NOTHING), (4, NOTHING)):
        monkeypatch.setattr(archive.places, "_size", made)
        monkeypatch.setattr(supplies, "supply_test", lambda *_: lambda asked: {key: [answered] * 24 if key == 1 else [] for key in asked})
        go_explore.relearn_keep(archive, Settings(), explorers, emulator, set(), [], set(), (), proven_health=True)
        lists.append(archive.hoard_list)
    assert lists[0] == "1+,2" and lists[-1] == "1,2"


@pytest.fixture
def relearned(monkeypatch):
    """Relearns the hoard list of an archive as byte 1's counts, what trying it says and how many tries raised and lowered it give it: (the list, the bytes asked about).
    Between two calls the run is resumed from its facts."""
    import go_explore
    import replay
    import workers
    from archive import Archive
    emulator, connection = workers.emulator(), facts.connect(":memory:")
    run, size, rooms = facts.new_run(connection, "test"), len(emulator.memory()), [("room", x, 0) for x in range(3)]
    explorers = SimpleNamespace(spare=lambda: contextlib.nullcontext(SimpleNamespace(map=map)), relearned=lambda *_: None)
    tally = hoard.new_tally(np.zeros(size, np.uint8)) | {"steps": 10_000, "away": dict.fromkeys(rooms, np.ones(size, bool))}
    packed = lambda kept: zlib.compress(pickle.dumps(kept))
    judge = Evidence()

    def relearn(up, down, says, raised, lowered=300, items=(), **options):
        nonlocal judge
        tally["up"][1], tally["down"][1], tally["small"][1], asked = up, down, up + down, []
        connection.execute("INSERT OR REPLACE INTO tallies (run, at_frames, tally, evidence) VALUES (?, 9, ?, ?)",
                           (run, packed(tally), packed({"supply_verdicts": (judge.questions, judge.odds, judge.made)})))
        archive = Archive(states=states.Store(connection), run=run)
        replay.load_the_rest(connection, run, archive)
        judge = archive.supply_verdicts
        def moments(emulator, archive, listed, *_):
            yield abs, []
            asked.extend(listed)
            return dict.fromkeys(listed, says), dict.fromkeys(listed, (0, 9)), dict.fromkeys(listed, (lowered, raised))
        monkeypatch.setattr(supplies, "moments", moments)
        monkeypatch.setattr(supplies, "answers", lambda settings, question: question[4])
        go_explore.relearn_keep(archive, Settings(), explorers, emulator, set(), [], {}, items, **options)
        return archive.hoard_list, asked
    return relearn


LISTED, DROPPED = (100, 201), (208, 400)  # rises and falls: spent twice as often as refilled, and 1.92 times


@pytest.mark.parametrize("supplies_stay, says, says_later, raised_later, later", [
    (True, [FIRED] * 24, [], 2, "1"), (False, [FIRED] * 24, [], 2, ""),  # P3's missiles
    (True, [FIRED] * 4, [], 2, ""),  # never proven
    (True, [FIRED] * 24, [FIRED] * 24, 2, "1"), (True, [FIRED] * 24, [NOTHING] * 24, 2, ""),  # asked again though its counts have dropped it
    (True, [FIRED] * 24, [NOTHING] * 8, 2, ""),  # no longer proven, not junk either
    (True, [FIRED] * 24, [FIRED] * 24, 300, "")])  # Zelda's pause flag, proven when kept saves had only seen it set: tries raise it as readily
def test_a_supply_proven_while_listed_stays_after_a_resume_until_trying_it_says_otherwise(relearned, supplies_stay, says, says_later, raised_later, later):
    assert relearned(*LISTED, says, 300, supplies_stay=supplies_stay) == ("1", [1])  # which way tries move it isn't held against a byte its counts list
    asked = [1] if supplies_stay and len(says) == 24 else []  # only what is proven costs more questions
    assert relearned(*DROPPED, says_later, raised_later, supplies_stay=supplies_stay) == (later, asked)


def test_a_proven_supply_found_to_be_an_item_is_no_longer_judged_as_a_supply(relearned):
    relearned(*LISTED, [FIRED] * 24, 2, supplies_stay=True)
    assert relearned(*DROPPED, [NOTHING] * 24, 2, items=(1,), supplies_stay=True) == (",".join(hoard.item_entries(1)), [])


GAINED = (50, 1)  # rises and falls of what goes up and stays
MARKED = {"supplies_stay": True, "proven_health": True}  # the list says what is proven


@pytest.mark.parametrize("lowered, raised, listed", [
    (91, 91, ""), (72, 42, ""),  # Metroid's timer, a countdown that kept saves have mostly seen set
    (32, 0, "1+"),  # Zelda's rupees and keys: only spent
    (1, 1, "1+")])  # moved too seldom to say
def test_what_goes_up_and_stays_by_its_counts_is_no_supply_when_tries_move_it_both_ways(relearned, lowered, raised, listed):
    assert relearned(*GAINED, [FIRED] * 24, 0, **MARKED)[0] == "1+"
    assert relearned(*GAINED, [], raised, lowered, **MARKED)[0] == listed


@pytest.mark.parametrize("lowered, raised, listed", [(91, 91, ""), (32, 14, ""), (32, 0, "1+"), (1, 1, "1+")])
def test_a_timer_is_never_proven_in_the_first_place(relearned, lowered, raised, listed):
    assert relearned(*GAINED, [FIRED] * 24, raised, lowered, **MARKED)[0] == listed


def test_how_tries_move_a_byte_is_asked_only_with_an_option(relearned):
    assert relearned(*GAINED, [FIRED] * 24, 91, 91, proven_health=True)[0] == "1+"


@pytest.mark.parametrize("counts", [GAINED, LISTED])
def test_with_proven_stays_every_byte_must_move_as_its_kind_does(relearned, counts):
    assert relearned(*counts, [FIRED] * 24, 91, 91, proven_stays=True)[0] == ""


@pytest.mark.parametrize("moved, kinds, verdict", [
    ((100, 2), {"must_fall": {5}}, "proven"),  # refilled now and then
    ((100, 90), {"must_fall": {5}}, "junk"),  # a position, a flag, a shot: it comes back as readily as it goes
    ((100, 90), {}, "proven"),  # neither kind
    ((0, 90), {"one_way": {5}}, "can't tell"),  # what goes up and stays isn't junk for rising
    ((90, 0), {"one_way": {5}}, "proven"),  # a supply that only refills were kept of so far
    ((97, 306), {"one_way": {5}}, "junk")])  # Zelda's pause flag, when kept saves had only seen it set
def test_a_byte_tries_raise_as_readily_as_they_lower_is_no_supply(monkeypatch, moved, kinds, verdict):
    def moments(*_):
        yield abs, []
        return {5: [None] * (24 if moved[0] else 0)}, {5: (0, 9)}, {5: moved}
    monkeypatch.setattr(supplies, "moments", moments)
    monkeypatch.setattr(supplies, "answers", lambda settings, asked: FIRED)
    emulator = SimpleNamespace(state_offsets=lambda _: [0])
    evidence = Evidence()
    evidence.judge(1, [5], supplies.supply_test(emulator, None, None, None, map, **kinds))
    assert evidence.verdict(5) == verdict


def doubled_twice(numbers):
    """A question whose second round hangs on the first's results."""
    first = yield abs, numbers
    second = yield str, [n for n in first if n > 2]
    return first, second


@pytest.mark.parametrize("numbers", [[-1, 2, -3, 4, 5], [1, 2], []])  # the last two: a round without items
def test_a_question_asked_beside_the_search_is_answered_as_at_once_in_whatever_order_its_items_come_back(numbers):
    beside, rng, out = supplies.Beside(doubled_twice(numbers), began=0, wait=1), np.random.default_rng(0), []
    while beside.answer is None:
        if beside.behind(10) and (rng.random() < 0.5 or not out):
            out.append(beside.queued.popleft())
        else:
            number, function, item = out.pop(rng.integers(len(out)))
            beside.result(number, function(item))
    assert beside.answer == supplies.played(doubled_twice(numbers), map)
    assert not beside.behind(10)


@pytest.mark.parametrize("items", [5, 500])
def test_a_question_takes_as_many_tasks_as_get_it_answered_by_the_next_relearn(items):
    beside, frames = supplies.Beside(doubled_twice(range(items)), began=100, wait=1000), 100
    assert not beside.behind(frames)
    while beside.answer is None:
        if beside.behind(frames):
            number, function, item = beside.queued.popleft()
            beside.result(number, function(item))
        else:
            frames += 1
    assert 400 < frames - 100 <= 1001


def test_real_supplies_are_judged_beside_the_search_as_at_once(armed):
    emulator, settings, archive = armed
    question = lambda: supplies.supply_question(emulator, settings, archive, [MISSILES, ENERGY], np.random.default_rng(3))
    beside = supplies.Beside(question(), 0, 1)
    while beside.answer is None:
        number, function, item = beside.queued.pop()
        beside.result(number, function(item))
    assert beside.answer == supplies.played(question(), map)


def test_beside_the_search_a_byte_without_a_verdict_joins_no_list_and_a_listed_one_stays(monkeypatch):
    import go_explore
    import workers
    from archive import Archive
    archive = Archive(states=states.Store(None), hoard_list="1", tally=hoard.new_tally(np.zeros(len(workers.emulator().memory()), np.uint8)) | {"steps": 1})
    monkeypatch.setattr(hoard, "learn", lambda tally, keep, junk=(), *_, **__: tuple(b for b in ("1", "2") if int(b) not in junk))
    asked = []
    relearn = lambda: go_explore.relearn_keep(archive, Settings(), SimpleNamespace(relearned=lambda *_: None), workers.emulator(), set(), [], set(), (),
                                              beside=lambda listed, question: asked.append(listed))
    relearn()
    assert archive.hoard_list == "1" and asked == [[1, 2]]
    archive.supply_verdicts.add(len(archive.places), {1: [NOTHING] * 24, 2: [FIRED] * 24})
    relearn()
    assert archive.hoard_list == "2"
