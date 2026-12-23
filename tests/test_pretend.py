"""The keep rule and the choice on pretend games (pretend.py): each test stands for a fault seen in real play. The ones
today's code still has are expected to fail; a fix makes them pass, and then says so here (strict)."""
from statistics import median

import pytest

import keep

import pretend_worlds as worlds
from archive import Archive
from pretend import BUTTONS, Door, Prize, World, play, step, steps_to_goal
from states import Store

known_fault = pytest.mark.xfail(strict=True, raises=AssertionError)


def middle_tries(world, most_tries, seeds=7, **options):
    return median(play(world, seed, most_tries, **options).tries for seed in range(seeds))


def share_of_wins_kept(world):
    scores = [play(world, seed, 400) for seed in range(4)]
    return sum(score.kept for score in scores) / sum(score.made for score in scores)


def test_a_door_opens_to_the_key_and_every_step_repeats_exactly():
    world = World("#######\n#k.S.D#\n#######", {"k": Prize("key"), "D": Door(items=("key",))}, junk=2)
    left, right = BUTTONS[:2]
    def after(*buttons):
        state = world.start()
        for button in buttons:
            state = step(world, state, button)
        return state
    assert after(right, right).at == (4, 1)
    fetched = after(left, left, right, right, right, right)
    assert fetched.at == (5, 1) and fetched.items == {"key"}
    assert fetched == after(left, left, right, right, right, right)


def test_every_quick_world_can_be_won():
    for world in (worlds.BOSS_FLAG, worlds.FAR_KEY, worlds.SHOT_DOOR, worlds.STARVED_RESTART):
        steps_to_goal(world)  # refuses one that can't be


def test_ridleys_kill_is_kept_though_it_cost_energy():
    """FINDINGS Dec 23: 77 kills made, 3 kept."""
    assert share_of_wins_kept(worlds.BOSS_PAYS) > 0.8


@known_fault
def test_a_kill_that_only_sets_an_unlisted_flag_is_kept():
    assert share_of_wins_kept(worlds.BOSS_FLAG_UNLISTED) > 0.8


@pytest.mark.parametrize("options", [pytest.param({}, marks=known_fault), {"item_age": True}])
def test_who_brings_a_new_item_back_to_old_ground_gets_tries_there(options):
    """FINDINGS Dec 22, --item-age."""
    assert middle_tries(worlds.FAR_KEY, 400, **options) < 100


@pytest.mark.parametrize("options", [pytest.param({}, marks=known_fault), {"proven_health": True}, {"errands": True, "keep_rule": keep.FOR_ERRANDS}])
def test_shots_for_a_door_arent_drowned_by_junk(options):
    """FINDINGS Dec 23, P3: healthy unarmed saves took the armed ones' places."""
    assert middle_tries(worlds.SHOT_DOOR_JUNK, 800, seeds=3, **options) < 800


@known_fault
def test_a_restart_beyond_a_wall_gets_tries_though_its_screen_is_empty():
    """FINDINGS Dec 23: weight 1/12,284, no try in 800M frames."""
    world = worlds.STARVED_RESTART
    archive = Archive(states=Store(None), hoard_list=world.hoard_list())
    play(world, 1, 3000, archive=archive)
    restarts = [i for i, place in enumerate(archive.places) if place[0] == "scroll" and place[3:] == world.find("R")]
    if not restarts:
        pytest.fail("nobody restarted there, so this shows nothing")
    assert sum(archive.attention.times_chosen[i] for i in restarts) > 0
