"""Who --errands sends, and where (errands.py)."""
import numpy as np

import hoard
from archive import Archive
from choice import Choice
from errands import Errands
from places import room_of
from states import Store

HALL, DOOR, BEYOND, OFF_MAP = (("scroll", x, 0, 16 * x, 0) for x in range(4))
LIST = hoard.marked("263,4217", {"263"}, hoard.PROVEN)


def world(tmp_path, *saves):
    """An archive of saves (place, energy) and its choice. The map: HALL -5- DOOR -10- BEYOND; weak ones (30) have been to all."""
    places = [HALL, DOOR, BEYOND]
    np.savez(tmp_path / "map", places=[repr(p) for p in places], rooms=[repr(room_of(p)) for p in places], best=[90, 30, 30],
             cost=np.array([[0, 5, 15, np.inf], [5, 0, 10, np.inf], [15, 10, 0, np.inf]], np.float32))
    a = Archive(states=Store(None))
    a.hoard_list = LIST
    for place, energy in saves:
        a.offer(place, b"", (energy, 0))
    return a, Choice(a, errands=Errands(a, tmp_path / "map.npz"))


def tried(choice, times=60):
    rng = np.random.default_rng(0)
    return {choice.archive.places[choice.pick(rng)] for _ in range(times)}


def test_the_strong_save_goes_where_only_weak_ones_have_been_and_the_weak_one_nearer_does_not(tmp_path):
    a, choice = world(tmp_path, (DOOR, 20), (HALL, 80))
    choice.errands.pick(np.random.default_rng(0))
    a.retire(0)  # else levels drawn from it let it go too
    assert tried(choice) == {HALL}


def test_the_nearest_goes_until_its_tries_cost_more_than_the_way_of_the_next(tmp_path):
    a, choice = world(tmp_path, (HALL, 80), (DOOR, 80))
    assert {a.places[choice.pick(np.random.default_rng(k))] for k in range(4)} == {DOOR}
    assert tried(choice) == {DOOR, HALL}


def test_with_every_room_seen_by_one_as_strong_or_a_place_off_the_map_the_usual_choice_picks(tmp_path):
    a, choice = world(tmp_path, (HALL, 80), (DOOR, 80), (BEYOND, 80))
    assert choice.errands.pick(np.random.default_rng(0)) is None and choice.pick(np.random.default_rng(0)) in (0, 1, 2)
    a, choice = world(tmp_path, (OFF_MAP, 95))
    assert choice.errands.pick(np.random.default_rng(0)) is None and choice.pick(np.random.default_rng(0)) == 0


def test_a_new_hoard_list_says_who_is_strong(tmp_path):
    a, choice = world(tmp_path, (HALL, 80))
    a.rehoard("263,4217", [])
    assert choice.errands.pick(np.random.default_rng(0)) is None
    a.rehoard(LIST, [])
    assert choice.errands.pick(np.random.default_rng(0)) == 0
