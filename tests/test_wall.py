"""What stops a group (wall.py): what the numbers come to, whom the keep rule turns away and why, what a try saw change, and a whole look."""
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import facts
import hoard
import keep
import states
import wall
import workers
from controls import pickable
from emulator import button_mask
from explorers import odds_of
from metroid.memory import GAME_MODE
from wall import GOAL, GROUND, PRESSES, CANT_TELL, NONE, Background, Living, Save, Try, between, beaten_by, buttons_of, counted, helps, is_better, kept_of, links, lost_of, page, share_of, wall_of, with_back

LIST = "263,4217,4218&255"  # energy, missiles, room for missiles


def a_try(*passed, blocks=(), died=False):
    return Try(frozenset(passed), frozenset(blocks), died, False, {})


def tries(of, **reached):
    """of tries: {what: how many of them, from the first on, reached it}; "died", and "block" for the block at (88, 20)."""
    return [a_try(*(name.replace("_", " ") for name, did in reached.items() if k < did and name not in ("died", "block")),
                  blocks=[(88, 20)] if k < reached.get("block", 0) else (), died=k < reached.get("died", 0)) for k in range(of)]


def looked(own=0, back=None, lent=0, arrived=0, kept=0, had=10 ** 5, still_play=60, up=0.2, block=0, back_block=0, unlisted=False, on_ground=0, ground_kept=0, nowhere=0, won_already=0, group=56, step=0, back_step=0, of=2000):
    """A look's numbers: how many of 2,000 tries an arm reached the goal, what was kept of those that arrived, the tries the group had."""
    told = {"own": tries(of, the_goal=own, on_the_way=step, block=block, new_ground=on_ground), "lent": tries(of, the_goal=lent)} | ({} if back is None else {"back": tries(of, the_goal=back, block=back_block, on_the_way=back_step)})
    spread = lambda least, middle, most: {"least": least, "middle": middle, "most": most}
    arrivals = lambda arrived, kept: {"arrived": arrived, "kept": kept, "beaten by": []}
    passed = {arm: {name: sum(name in t.passed for t in done) for name in (GOAL, GROUND, "on the way")} for arm, done in told.items()}
    result = {"facts": "f", "run": 1, "group": "g", "goal": "goal", "notes": [], "keep rule": keep.RULE, "asked": ["on the way"],
              "live saves": 100, "saves": 60, "still play": still_play, "share": had is not None and {"group": had, "of": 10 ** 6} or None,
              "buttons": {"UP": {"group": up, "even": 0.2}}, "supplies": {"263": {"listed": not unlisted, "group": spread(group and 32, group, group), "all live": spread(1, 3, 56)}}, "lent": {263: 56},
              "tries": {arm: len(done) for arm, done in told.items()}, "passed": passed, "died": {arm: 0 for arm in told}, "nowhere": nowhere,
              "helps": helps(told, GOAL, ["on the way"]), "kept": {GOAL: arrivals(arrived, kept), GROUND: arrivals(on_ground, ground_kept)},
              "as good at the goal": won_already, "seconds": {"reading": 1, "all": 2}, "cores": 4}
    chain = links(result)
    return result | {"links": chain, "wall": wall_of(chain)}


@pytest.fixture
def at_power_on(monkeypatch):
    """An emulator of its own, as in a program just begun."""
    monkeypatch.setattr(workers, "_mine", None)


def ok(result, name):
    return next(link["ok"] for link in result["links"] if link["link"] == name)


LOST_UP, ARRIVE = dict(up=0.0002), dict(own=27, arrived=26)


@pytest.mark.parametrize("numbers, wall", [
    (dict(), CANT_TELL),
    (ARRIVE | dict(kept=20), NONE),
    (ARRIVE | dict(kept=0), "kept"),
    (ARRIVE | dict(kept=0, had=20), "tries"),  # in the order a save meets them
    (dict(had=31), "tries"),  # even at the best rate left possible they'd have brought 0.06
    (dict(had=1900), CANT_TELL), (dict(had=2100), CANT_TELL),  # no cliff between them
    (dict(had=None), CANT_TELL),
    (dict(own=12, arrived=12), CANT_TELL),  # none kept, but too few to be sure
    (dict(own=12, won_already=9), CANT_TELL),  # they only reached places where somebody as good is already
    (LOST_UP | dict(back=60), "buttons"),
    (LOST_UP | dict(back=0, back_step=60), "buttons"),  # nobody passed, but a step that was asked about
    (LOST_UP | dict(back=0, back_block=60), CANT_TELL),  # a block that changes is a hint
    (LOST_UP | dict(back=0), CANT_TELL),  # a lost button that makes no difference isn't blamed
    (LOST_UP | ARRIVE | dict(kept=20, back=27, back_step=60), NONE),  # nor for a step, where the goal is reached without
    (dict(lent=40), "strength"),
    (dict(unlisted=True), "listed"),
    (dict(unlisted=True, group=0), CANT_TELL),  # what they have none of may be missing there
    (ARRIVE | dict(unlisted=True, kept=20), NONE),  # kept all the same
    (dict(still_play=10, nowhere=1960), "alive"),
    (dict(still_play=10, nowhere=1100), CANT_TELL),  # half of them live
    (dict(still_play=10, nowhere=1990, on_ground=10), CANT_TELL),  # nearly dead, and still they get further (the Long Beam's door)
    (LOST_UP | dict(still_play=10, nowhere=1990, back=40), "buttons")])  # their own tries die for want of a button
def test_the_wall_is_the_first_link_shown_broken(numbers, wall):
    result = looked(**numbers)
    assert result["wall"] == wall
    assert f"THE WALL: {wall.upper()}" in "\n".join(page(result)) and ("What would tell" in "\n".join(page(result))) == (wall == CANT_TELL)


@pytest.mark.parametrize("arrived, kept, says", [(0, 0, None), (5, 0, None), (12, 0, None), (16, 0, None), (17, 0, False), (200, 10, False), (5, 5, True), (12, 3, None), (26, 20, True)])
def test_keeping_is_ok_only_when_shown(arrived, kept, says):
    """FINDINGS Dec 23: "ok" at 12 arrivals and none kept would have passed a trial whose wins are all thrown away."""
    assert ok(looked(own=arrived, arrived=arrived, kept=kept, on_ground=300, ground_kept=300), "kept") is says  # what new ground keeps hides nothing


def test_nothing_is_ok_where_nothing_arrived():
    chain = {link["link"]: link for link in looked(up=0.05)["links"]}
    assert {name for name, link in chain.items() if link["ok"] is None} == {"buttons", "strength", "tries", "passes", "kept"}
    assert "none was given back (least: UP, 0.25 of even)" in chain["buttons"]["why"]  # not tested, and it says so


def test_a_gain_that_isnt_clear_is_told_in_numbers():
    assert "50 of 2,000 with supplies lent, 20 of 2,000 as the run plays: not clearly more often" in str(looked(own=20, lent=50)["links"])


def saves_pressing(lost, count=3):
    choices = pickable(PRESSES)
    weights = np.where([bool(int(press) & button_mask(lost)) for press in PRESSES[:choices]], -12, np.linspace(0, 2, choices)).astype(np.float16)
    return [Save(k, b"", (), (), weights.tobytes()) for k in range(count)]


def test_no_button_is_lost_to_a_run_with_odd_tries():
    assert lost_of(buttons_of(saves_pressing("UP"), odd_tries=False)) == ["UP"]
    assert lost_of(buttons_of(saves_pressing("UP"), odd_tries=True)) == []
    assert lost_of(buttons_of([Save(0, b"", (), (), None)], odd_tries=False)) == []


def test_a_button_given_back_leaves_the_other_habits():
    style, up = saves_pressing("UP")[0].style, np.array([bool(int(press) & button_mask("UP")) for press in PRESSES[:pickable(PRESSES)]])
    before, after = odds_of(wall.style_values(style)), odds_of(with_back(style, button_mask("UP")))
    assert after[up] == pytest.approx(1 / len(after)) and after[~up] / after[~up].sum() == pytest.approx(before[~up] / before[~up].sum())


def living(*saves, hoard_list=LIST):
    """(place, energy, missiles, room for missiles, in the group, at the goal) each."""
    places, energy, missiles, room, group, past = zip(*saves)
    held = np.array([energy, missiles, room], float).T
    return Living([([(k, place, 0) for k, place in enumerate(places)], held, held[:, :2].astype(int), np.array(group), np.array(past))], hoard_list, [263, 4217])


def a_find(place, *held, at_goal=True):
    return Try(frozenset({GOAL} if at_goal else ()), frozenset(), False, False, [(place, hoard.holdings_blob(held, LIST), 0, at_goal, held[:2])])


def told_of(live, *finds):
    return kept_of([counted(t, live) for t in finds], live, keep.RULE)


def test_a_goal_already_lived_in_by_as_good_a_save_is_no_keeping_wall():
    live = living(("start", 50, 70, 95, True, False), ("won", 56, 79, 95, False, True), ("weak", 3, 50, 100, False, True))
    assert told_of(live, a_find("won", 50, 70, 95))[GOAL]["arrived"] == 0
    turned_away = told_of(live, a_find("weak", 50, 70, 95))
    assert (turned_away[GOAL]["arrived"], turned_away[GOAL]["kept"]) == (1, 0) and "100 v 95" in turned_away[GOAL]["beaten by"][0][0]
    assert told_of(live, a_find("empty", 50, 70, 95))[GOAL]["kept"] == 1
    assert told_of(live, a_find("start", 56, 79, 95))[GOAL] == {"arrived": 1, "kept": 1, "beaten by": []}  # a boss killed where the group stands: they are as good, but haven't won


def test_a_find_that_dies_at_the_goal_did_not_arrive(monkeypatch, at_power_on):
    state, question = Path("cache/col11-bottom.state").read_bytes(), wall.Question("", 0, None, (), "", "m[GAME_MODE] == PLAYING")
    assert wall.stands_at_goal(question, state)
    moments = iter([True, True, False])
    monkeypatch.setattr(wall, "says", lambda expression, memory: next(moments))
    assert not wall.stands_at_goal(question, state)  # there now, and once it plays, and gone 3 s later


def test_lending_takes_nothing_away(at_power_on):
    emulator = workers.emulator()
    state = Path("cache/col11-bottom.state").read_bytes()
    has = int(emulator.memory(state)[GAME_MODE])
    lent = lambda amount: int(emulator.memory(wall.with_at_least(emulator, state, {GAME_MODE: amount}))[GAME_MODE])
    assert 0 < has < 255 and lent(has - 1) == has and lent(has + 1) == has + 1


def test_what_a_try_does_after_a_game_over_doesnt_count(monkeypatch, at_power_on):
    """A restart after a death can stand at the goal."""
    state = Path("cache/col11-bottom.state").read_bytes()
    find = lambda steps: ((steps, 0), [(state, steps, (1.0,), None)])
    segment = SimpleNamespace(actions=bytes(9), respawned_at=5, died=False, candidates=dict([find(4), find(7)]))
    monkeypatch.setattr(wall, "explore", lambda *_: segment)
    monkeypatch.setattr(wall, "anchors_of", lambda *_: {})
    monkeypatch.setattr(wall, "on_the_way", lambda emulator, question, state, position, pressed: (frozenset(), frozenset([len(pressed)])))
    question = wall.Question("", 0, SimpleNamespace(hoard_list="1"), (), "", "")
    done = wall.one_try(question, Save(0, state, (0, 0), (0, 0), None), 1, wall.Given())
    assert done.blocks == {5} and [place for place, *_ in done.finds] == [4]


def test_new_ground_is_reached_with_the_items_whatever_was_lent():
    live = living(("start", 50, 70, 95, True, False))
    poorer = counted(a_find("far", 10, 70, 95, at_goal=False), live)
    assert GROUND in poorer.passed and not poorer.finds[GROUND]  # there, but not as strong as the group
    assert GROUND not in counted(a_find("far", 50, 70, 90, at_goal=False), live).passed


def test_tries_are_counted_along_the_line_while_it_was_as_strong(tmp_path):
    """Save 3 took over from 2, that from 1 (weak then), 1 from 0; 4 replaced 0 without its tries."""
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "test")
    energy = [50, 3, 50, 56, 56]
    with connection:
        facts.append(connection, "hoardings", {"run": [run], "id": [0], "at_frames": [0], "list": [LIST], "chunk": [0]})
        facts.append(connection, "saves", {"run": [run] * 5, "row": list(range(5)), "chunk": [0] * 5, "replaces": [None, 0, 1, 2, 0], "inherits": [0, 1, 1, 1, 0], "hoarding": [0] * 5,
                                           "supplies": [hoard.holdings_blob((e, 70, 95), LIST) for e in energy]})
        starts = [0] * 7 + [1] * 1000 + [2] * 20 + [3] * 3 + [4] * 500
        facts.append(connection, "tries", {"run": [run] * len(starts), "try": list(range(len(starts))), "chunk": [0] * len(starts), "start": starts})
    least = living(("start", 50, 70, 95, True, False)).least_held()
    assert share_of(connection, run, np.array([3]), least) == {"group": 7 + 20 + 3, "of": len(starts)}
    assert share_of(connection, run, np.array([4]), least)["group"] == 500
    assert share_of(connection, run, np.array([2, 3]), least)["group"] == 7 + 20 + 3  # 2 lives on beside the save that took over from it: its tries count once


def test_a_strong_save_turned_away_for_five_missiles_of_room_says_so():
    """FINDINGS Dec 23: 380 energy lost the lift out of Kraid's Lair to 30."""
    visit = lambda *holdings: keep.Visit(holdings, 1, 0)
    strong, weak = visit(56, 79, 95), visit(3, 50, 100)
    assert "holding 4218&255 ($687A MAX_MISSILES) 100 v 95" in beaten_by(keep.RULE, strong, [weak], LIST)
    assert beaten_by(keep.RULE, strong, [visit(3, 50, 95)], LIST) is None
    assert "holding 4217 ($6879 CURRENT_MISSILES) 90 v 1" in beaten_by(keep.RULE, visit(56, 1, 95), [visit(3, 90, 95)], LIST)
    assert beaten_by(keep.RULE, strong, [], LIST) is None


def test_the_background_notes_what_changes_where_it_was_seen_and_nothing_after_a_redraw():
    def table(*opened):
        tiles = np.ones(2048, np.uint8)
        for row, column in opened:
            tiles[row * 32 + column] = 0
        return tiles.tobytes()
    background = Background((0, 0))
    background.see(table(), (0, 0), (0, 0))
    background.see(table((10, 12), (10, 13), (0, 5)), (0, 0), (0, 0))  # a block's two tiles, and one at the rim
    assert background.changed == {(5, 6)}
    background.see(bytes(2048), (0, 0), (0, 0))  # another screen
    background.see(table(), (0, 0), (0, 0))
    assert background.changed == {(5, 6)} and background.lost


def test_rates_and_chances():
    assert between(0, 3000)[0] == 0 and between(0, 3000)[1] == pytest.approx(0.0012, abs=0.0002)
    assert is_better(20, 1000, 0, 1000) < 1e-5 < 0.3 < is_better(3, 1000, 2, 1000)


def test_a_whole_look(tmp_path, at_power_on):
    """Two saves at the foot of Brinstar's first shaft; the one that lives beside them holds more missiles."""
    state = Path("cache/col11-bottom.state").read_bytes()
    connection = facts.connect(tmp_path / "facts.sqlite")
    states.use(connection)
    run = facts.new_run(connection, "test", policy={"keep_rule": keep.RULE, "place_grain": 1.0})
    with connection:
        facts.append(connection, "hoardings", {"run": [run], "id": [0], "at_frames": [0], "list": [LIST], "chunk": [0]})
        facts.append(connection, "saves", {"run": [run] * 2, "row": [0, 1], "chunk": [0, 0], "place": [repr(("scroll", 0, 0, k, 0)) for k in range(2)], "x": [0, 0], "y": [0, 0]})
        facts.append(connection, "tries", {"run": [run] * 4, "try": [0, 1, 2, 3], "chunk": [0, 0, 1, 1], "start": [0, 1, 1, 1]})
        connection.executemany("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", [(run, row, states.pack(state)) for row in range(2)])
    wall.facts_at.cache_clear()
    result = wall.look(tmp_path / "facts.sqlite", run, "row == 1", steps={"in play": "m[GAME_MODE] == PLAYING", "in the air": "m[ROOM_Y] < 100"}, tries=10, cores=2)
    assert result["saves"] == 1 and result["share"] == {"group": 3, "of": 4}
    assert result["tries"] == {"own": 10}  # no supply is proven, no button lost and result["still play"] == 1
    assert not any("in play" in passed for passed in result["passed"].values())  # true from the start: not something reached
    assert result["kept"][GROUND]["arrived"] > 0 and len(list(page(result))) > 10
    states.use(None)
