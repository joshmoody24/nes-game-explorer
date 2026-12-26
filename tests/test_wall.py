"""What stops a group (wall.py): what the numbers come to, whom the keep rule turns away and why, what a try saw change, and a whole look."""
import pickle
import zlib
from pathlib import Path

import numpy as np
import pytest

import facts
import go_explore
import hoard
import keep
import states
import supplies
import wall
from wall import GOAL, GROUND, Background, between, beaten_by, is_better, links, page

LIST = "263,4217,4218&255"  # energy, missiles, room for missiles


def looked(own=0, odd=0, even=0, lent=0, arrived=0, kept=0, had=1000, plays=60, up=0.2, step=None, unlisted=False, on_ground=0, ground_kept=None, died=0, of=2000, proven=True):
    """A look's numbers: how many of 2,000 tries an arm reached the goal, what was kept of those that arrived, the tries the group had."""
    def helped(arm, did, name=GOAL, own_did=own):
        chance = is_better(did, of, own_did, of)
        return {"step": name, "arm": arm, "did": did, "of": of, "own did": own_did, "own of": of, "times": did / max(own_did, 1), "chance": chance, "pressed": {}} if did >= 3 * max(own_did, 1) and chance < 0.01 else None
    supply = {"listed": not unlisted, "group": {"least": 32, "middle": 56, "most": 56}, "all live": {"least": 1, "middle": 3, "most": 56}}
    result = {"facts": "f", "run": 1, "group": "g", "goal": GOAL, "notes": [], "keep rule": keep.RULE, "played as": "own", "live saves": 100, "saves": 60, "rooms": {"(2, 21, 7)": 60},
              "left alone": {"plays": plays, "dies": 60 - plays}, "share": had is not None and {"all": {"group": had, "of": 10 ** 6}} or None,
              "buttons": {"UP": {"group": up, "even": 0.2, "past": None}}, "supplies": {"263": supply} if proven else {}, "amounts": {"lent": {263: 56}, "cut": {263: 1}},
              "tries": dict.fromkeys(wall.ARMS if proven else ("own", "odd", "even"), of), "passed": {"own": {GOAL: own}, "odd": {GOAL: odd}, "even": {GOAL: even}, "lent": {GOAL: lent}, "cut": {}},
              "died": dict.fromkeys(wall.ARMS, died), "lowest": {arm: {} for arm in wall.ARMS},
              "helps": {"buttons": step and helped("even", step, ("block", 88, 20)) or helped("even", even), "strength": helped("lent", lent)},
              "kept": {GOAL: {"tries that arrived": arrived, "with one kept": kept, "finds": arrived, "finds kept": kept, "beaten by": []},
                       GROUND: {"tries that arrived": on_ground, "with one kept": on_ground if ground_kept is None else ground_kept, "finds": on_ground, "finds kept": on_ground, "beaten by": []}}, "seconds": {"reading": 1, "all": 2}, "cores": 4}
    return result | {"links": links(result)}


@pytest.mark.parametrize("numbers, broken, cant_tell", [
    (dict(own=13, arrived=26, kept=0), "kept", ""),
    (dict(own=13, arrived=26, kept=0, had=20), "share kept", ""),  # too few tries to arrive, and those that would are turned away
    (dict(own=13, arrived=26, kept=20, had=20), "share", ""),
    (dict(own=13, arrived=26, kept=20), "", ""),
    (dict(even=60, up=0.0002), "buttons passes", "share kept"),
    (dict(step=60, up=0.0002), "buttons passes", "share kept"),  # nobody passed, but a block opened only at even odds
    (dict(even=60, up=0.2), "passes", "buttons share kept"),  # no button is lost: other habits help, but not by one it lacks
    (dict(lent=40), "passes strength", "share kept"),
    (dict(), "passes", "share kept"),
    (dict(proven=False), "passes", "listed share kept strength"),  # nothing to look for on the list, nothing to lend
    (dict(unlisted=True), "listed passes", "share kept"),  # what they are strong in fell off the hoard list
    (dict(on_ground=200, ground_kept=0), "passes", "share kept"),  # turned away on the way: only a guess
    (dict(on_ground=200, had=31), "share passes", ""),  # the goal is several tries away, and they had few
    (dict(on_ground=200, had=9000), "passes", "share"),
    (dict(plays=10, died=1200), "alive passes", "share kept"),
    (dict(plays=10, died=200, lent=40), "passes strength", "alive share kept"),  # standing still kills them, playing on doesn't
    (dict(own=13, arrived=26, kept=20, had=None), "", "share")])  # nobody can say how many tries they had
def test_which_links_are_broken_and_which_it_cant_tell(numbers, broken, cant_tell):
    result = looked(**numbers)
    said = lambda ok: " ".join(link["link"] for link in result["links"] if link["ok"] is ok)
    assert (said(False), said(None)) == (broken, cant_tell)
    assert [line.split()[1] for line in page(result) if line.startswith("   NO ")] == broken.split()


def test_a_strong_save_turned_away_for_five_missiles_of_room_says_so():
    """FINDINGS Dec 23: 380 energy lost the lift out of Kraid's Lair to 30."""
    visit = lambda *holdings: keep.Visit(holdings, 1, 0)
    strong, weak = visit(56, 79, 95), visit(3, 50, 100)
    assert "holding more items (4218&255 ($687A MAX_MISSILES) 100 v 95)" in beaten_by(strong, [weak], LIST)
    assert beaten_by(strong, [visit(3, 50, 95)], LIST) is None
    assert "higher sum" in beaten_by(visit(56, 1, 95), [visit(3, 90, 95)], LIST)
    assert beaten_by(strong, [], LIST) is None
    marked = hoard.marked(LIST, {"263", "4217"})
    assert "more proven supplies" in beaten_by(visit(56, 1, 95), [visit(3, 90, 95)], marked)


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


@pytest.mark.parametrize("listed", [LIST, hoard.marked(LIST, {"263", "4217"})])
def test_a_whole_look(tmp_path, listed):
    """Two saves at the foot of Brinstar's first shaft; the one that lives beside them holds more missiles."""
    state = Path("cache/col11-bottom.state").read_bytes()
    connection = facts.connect(tmp_path / "facts.sqlite")
    states.use(connection)
    run = facts.new_run(connection, "test", policy={"keep_rule": keep.RULE, "place_grain": 1.0}, settings=dict.fromkeys(go_explore.PLAYER, ""))
    with connection:
        facts.append(connection, "hoardings", {"run": [run], "id": [0], "at_frames": [0], "list": [listed], "chunk": [0]})
        facts.append(connection, "saves", {"run": [run] * 2, "row": [0, 1], "chunk": [0, 0], "place": [repr(("scroll", 0, 0, k, 0)) for k in range(2)], "x": [0, 0], "y": [0, 0]})
        facts.append(connection, "tries", {"run": [run] * 4, "try": [0, 1, 2, 3], "chunk": [0, 0, 1, 1], "start": [0, 1, 1, 1]})
        connection.executemany("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", [(run, row, states.pack(state)) for row in range(2)])
    wall.facts_at.cache_clear()
    result = wall.look(tmp_path / "facts.sqlite", run, "row == 1", steps={"in play": "m[GAME_MODE] == PLAYING", "in the air": "m[ROOM_Y] < 100"}, tries=10, cores=2)
    assert result["saves"] == 1 and result["share"] == {"all": {"group": 3, "of": 4}, "last chunk": {"group": 2, "of": 2}}
    assert set(result["tries"].values()) == {10} and result["left alone"] == {"plays": 1}
    assert not any("in play" in passed for passed in result["passed"].values())  # true from the start: not something reached
    assert result["kept"][GROUND]["tries that arrived"] > 0 and len(list(page(result))) > 10
    states.use(None)


def noted_run(tmp_path, listed=LIST, **policy):
    """(connection, run) of a run that has played, with this hoard list."""
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "test", policy={"keep_rule": keep.RULE, "place_grain": 1.0} | policy, settings=dict.fromkeys(go_explore.PLAYER, ""))
    with connection:
        facts.append(connection, "hoardings", {"run": [run], "id": [0], "at_frames": [0], "list": [listed], "chunk": [0]})
    return connection, run


def test_its_tries_press_the_skills_the_run_had_learned_by_the_end(tmp_path):
    """They pressed none, whatever the run knew (code review Dec 24)."""
    connection, run = noted_run(tmp_path, learn_skills=True)
    pressed = lambda run, *options: wall.as_the_run_plays(connection, run, options, ())[0].skills
    says = lambda run, *options: any("knows no skill" in note for note in wall.as_the_run_plays(connection, run, options, ())[3])
    assert pressed(run) == "" and says(run)
    with connection:
        connection.executemany("INSERT INTO skills (run, at_frames, byte, text) VALUES (?, ?, ?, ?)", [(run, 0, 4217, "SELECT"), (run, 1, 4217, "270=1?B:SELECT,B"), (run, 1, 263, "")])
    assert pressed(run) == "270=1?B:SELECT,B" and not says(run)
    assert pressed(run, "--no-learn-skills") == "" and not says(run, "--no-learn-skills")
    _, without = noted_run(tmp_path)
    assert pressed(without) == "" and not says(without)
    assert says(without, "--learn-skills")


def test_the_options_asked_for_keep_as_a_fork_with_them_would(tmp_path):
    """--proven-health marks what the judge proved; it crashed (code review Dec 24)."""
    connection, run = noted_run(tmp_path)
    judged = supplies.Evidence(odds={263: np.full(len(supplies.QUESTIONS), supplies.SURE), 4217: np.full(len(supplies.QUESTIONS), supplies.SURE - 1)})
    evidence = {"supply_verdicts": (judged.questions, judged.odds, judged.made)}
    with connection:
        connection.execute("INSERT INTO tallies (run, at_frames, evidence) VALUES (?, 0, ?)", (run, zlib.compress(pickle.dumps(evidence))))
    listed = lambda *options: wall.as_the_run_plays(connection, run, options, ())[0].hoard_list
    assert listed() == listed("--item-age") == LIST
    assert listed("--proven-health") == hoard.marked(LIST, {"263"}) != LIST
    assert wall.proven_in(connection, run) == {263}


def test_a_look_at_a_run_that_dreamt_places_and_keeps_as_the_run_did(tmp_path):
    connection, run = noted_run(tmp_path, listed=f"{LIST},9&255?", dream=True)
    with connection:
        connection.execute("INSERT INTO dreams (run, chunk, at_frames, room, tried, found, frames) VALUES (?, 0, 0, ?, 1, ?, 1)", (run, '["room", 1, 0]', "[[7, [[[8, 1, 1], 7]], 7, 40]]"))
    seen = lambda *options: wall.as_the_run_plays(connection, run, options, ())[0]
    assert seen().bosses == ((("room", 1, 0), 7, ((8, 1, 1),)),)
    assert seen("--proven-health").hoard_list == f"{LIST},9&255?"  # nothing is proven here


def test_a_checkout_whose_judge_cant_say_what_is_proven_is_refused_by_name(tmp_path, monkeypatch):
    connection, run = noted_run(tmp_path)
    monkeypatch.setattr(supplies, "Evidence", type("Evidence", (), {}))
    with pytest.raises(SystemExit, match=f"{Path(supplies.__file__).parent} is too old for this wall.py"):
        wall.as_the_run_plays(connection, run, (), ())


def test_a_checkout_without_a_module_wall_plays_by_is_refused(tmp_path):
    for module in Path(wall.__file__).parent.glob("*.py"):
        (tmp_path / module.name).touch()
    assert wall.too_old(tmp_path) is None
    (tmp_path / "listening.py").unlink()
    assert "has no listening," in wall.too_old(tmp_path)
