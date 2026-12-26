"""The border to a game (moment.py): a moment is a value, stands where the explorer says, and doesn't give out a state that was tampered with."""
import copy
import dataclasses
import pickle

import numpy as np
import pytest

from dice import Dice
import game
import explorers
import game_position
import workers
from explorers import Settings, explore, place_of_state
from listening import Experience
from metroid.memory import GAME_MODE, GAME_OVER
from moment import BUTTONS, Changed, Moment
from reckoning import Reckoning
from shared_places import Known
from test_anchors import STAND, Screen, after

SETTINGS = Settings(player_bytes="782,781")


@pytest.fixture(scope="module")
def start():
    return game.current().start_game(workers.emulator())


def begun(state, settings=SETTINGS):
    return Moment.of(state, (0, 0), settings)


def pressed(moment, buttons):
    for button in buttons:
        moment = moment.press(button)
    return moment


def film(steps, seed=0):
    return np.repeat(np.random.default_rng(seed).choice(BUTTONS, steps // 5), 5).tolist()


@pytest.mark.parametrize("model", ["", "stored"])
def test_it_stands_where_a_try_of_the_explorer_files_the_same_buttons(start, model, monkeypatch):
    monkeypatch.setattr(explorers, "STEPS_PER_TRY", 300)
    settings, emulator = dataclasses.replace(SETTINGS, game_position=game_position.named(model)), workers.emulator()
    places = {}
    for seed in range(4):
        segment = explore(emulator, Dice(seed), settings, Known(), Experience(), 0, start, 0, place_of_state(emulator, start, settings), (0, 0))
        found = {place: state for (place, _), finds in segment.candidates.items() for state, *_ in finds}
        moment = begun(start, settings)
        for button in segment.actions:
            moment = moment.press(button)
            if found.get(moment.place()) == moment.state:
                places[seed, moment.place()] = True
        assert {place for s, place in places if s == seed} == found.keys()
    assert len(places) > 40


def test_pressing_or_changing_a_moment_leaves_it_as_it_was(start):
    moment = pressed(begun(start), film(50))
    before = moment.state, moment.place()
    ends = [pressed(moment, film(200, seed)) for seed in (1, 2, 1)]
    moment.changed({5: 7})
    assert (moment.state, moment.place()) == before
    assert ends[0].state == ends[2].state != ends[1].state and ends[0].place() == ends[2].place()


def test_what_one_way_on_sees_another_doesnt_know():
    known = {99: (0, 0)}
    camera = Reckoning(Screen, ((0, 0), 1), (0, 0), known)
    one, other = copy.copy(camera), copy.copy(camera)
    after(one, *[((0, 0), 1)] * STAND)
    assert len(one.new_anchors) == 1 and not other.new_anchors and not camera.new_anchors and known == {99: (0, 0)}
    look, = one.new_anchors
    further = copy.copy(copy.copy(one))
    assert further.anchors[look] == (0, 0) and further.anchors[99] == (0, 0) and look not in other.anchors
    assert further.anchors.maps[1] is known  # not a layer more with each step


def test_the_camera_is_followed_by_the_games_bytes_only_where_the_run_was(start):
    follow = lambda model, *anchors: game_position.followed(dataclasses.replace(SETTINGS, game_position=game_position.named(model)), workers.emulator(), start, (0, 0), *anchors)
    assert isinstance(follow("stored"), game_position.Follower) and isinstance(follow(""), Reckoning)
    looks = {99: (0, 0)}
    assert follow("", looks).anchors is looks and follow("").anchors == {}


def test_where_the_place_isnt_sure_there_is_none(start):
    moment = begun(start)
    assert moment.place() is not None
    moment._camera.sure = False
    assert moment.place() is None


def test_a_game_over_has_no_place(start):
    """The camera is as sure there as ever: 9 of 9 real ones gave a place, so the dead counted as arrived (code review Dec 24)."""
    assert begun(start).place() is not None and begun(start).changed({GAME_MODE: GAME_OVER}).place() is None


def test_a_change_is_in_its_memory_and_nowhere_else(start):
    moment = begun(start)
    changed = moment.changed({5: 7, 0x900: 9})  # one of each kind of memory
    mine, theirs = moment.memory(), changed.memory()
    assert (theirs[5], theirs[0x900]) == (7, 9) and set(np.flatnonzero(mine != theirs)) <= {5, 0x900}


def test_a_changed_moment_never_gives_out_its_state(start):
    changed = begun(start).changed({5: 7})
    for moment in (changed, changed.press(0), pressed(changed, film(20)), changed.changed({5: 0}), changed.changed({})):
        with pytest.raises(Changed):
            moment.state
    assert begun(start).changed({}).state == start


def test_no_moment_leaves_its_process(start):
    for moment in (begun(start), begun(start).changed({5: 7})):
        with pytest.raises(TypeError):
            pickle.dumps(moment)
        with pytest.raises(TypeError):
            copy.deepcopy([moment])


def test_what_lasts_is_true_now_and_three_seconds_later_and_the_frames_are_counted(start):
    moment, profile = begun(start), game.current()
    clock = lambda memory: int(memory[0x2D])  # a frame counter
    now = clock(moment.memory())
    assert moment.lasts(lambda memory: profile.labels(memory)[-1] == profile.playing_mode) == (True, 180)
    assert moment.lasts(lambda memory: clock(memory) == now) == (False, 180)
    assert moment.lasts(lambda memory: clock(memory) != now) == (False, 0)
