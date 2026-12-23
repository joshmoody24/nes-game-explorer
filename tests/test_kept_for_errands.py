"""--errands keeps, beside a place's foremost saves, every one that nobody there holding all its items matches in some proven supply (keep.FOR_ERRANDS);
ordinary tries start from the foremost alone (choice.Foremost)."""
import numpy as np
import pytest

import go_explore
import hoard
import keep
from archive import Archive
from choice import Choice
from states import Store

SPOT = ("scroll", 1, 0, 20, 5)
LIST = hoard.marked("263,4217,500,4218&255,4219&1", {"263", "4217"})  # energy, missiles, junk, missile room, Kraid dead


def kept(*offers, hoard_list=LIST):
    a = Archive(states=Store(None), keep_rule=keep.FOR_ERRANDS, hoard_list=hoard_list)
    for held in offers:
        a.offer(SPOT, b"", held)
    return {a.holdings[i] for i in a.index[SPOT]}


def test_a_strong_save_stays_beside_a_weak_one_with_more_room():
    weak, strong = (3, 50, 0, 100, 1), (56, 79, 0, 95, 1)
    assert kept(weak, strong) == kept(strong, weak) == {weak, strong}


def test_a_save_matched_in_every_proven_supply_by_a_holder_of_its_items_goes_whatever_junk_it_has():
    assert kept((30, 5, 200, 95, 1), (31, 6, 0, 95, 1)) == {(31, 6, 0, 95, 1)}
    assert kept((30, 5, 200, 95, 0), (31, 6, 0, 95, 1)) == {(31, 6, 0, 95, 1)}
    assert kept((30, 5, 0, 95, 1), (31, 6, 0, 95, 0)) == {(30, 5, 0, 95, 1), (31, 6, 0, 95, 0)}  # the stronger one lacks an item


def test_different_saves_may_match_it_in_different_supplies():
    assert kept((50, 0, 0, 95, 1), (0, 50, 0, 95, 1), (20, 20, 0, 95, 1)) == {(50, 0, 0, 95, 1), (0, 50, 0, 95, 1)}


def test_the_foremost_stays_though_matched_in_every_supply():
    assert kept((50, 0, 0, 95, 1), (0, 50, 0, 95, 1), (40, 40, 0, 95, 1)) == {(50, 0, 0, 95, 1), (0, 50, 0, 95, 1), (40, 40, 0, 95, 1)}


def test_without_a_proven_supply_it_keeps_what_the_ordinary_rule_keeps():
    rng, plain = np.random.default_rng(0), ",".join(hoard.entries(LIST))
    for _ in range(200):
        offers = [tuple(map(int, held)) for held in rng.integers(0, 4, (6, 5))]
        a = Archive(states=Store(None), hoard_list=plain)
        for held in offers:
            a.offer(SPOT, b"", held)
        assert kept(*offers, hoard_list=plain) == {a.holdings[i] for i in a.index[SPOT]}


def test_what_stays_does_not_hang_on_the_order_of_arrival():
    rng, amounts = np.random.default_rng(1), [0, 1]
    items = lambda held: dict(hoard.items_held(held, LIST))
    for _ in range(200):
        offers = [(energy, missiles, 0, room, kraid) for energy, missiles, room, kraid in rng.integers(0, 4, (7, 4)).tolist()]
        stay = kept(*offers)
        assert stay == kept(*(offers[k] for k in rng.permutation(7)))
        for gone in set(offers) - stay:
            assert all(any(other[k] >= gone[k] and all(items(other).get(e, 0) >= v for e, v in items(gone).items()) for other in stay) for k in amounts)


@pytest.mark.parametrize("flags, rule", [([], keep.RULE), (["--errands"], keep.FOR_ERRANDS)])
def test_a_run_pins_the_rule_its_flag_names(flags, rule):
    policy = go_explore.policy_of(go_explore.parse_arguments(["a-run", *flags])[0])
    assert policy.keep_rule == rule == keep.rule_of({"keep_rule": rule})


def test_errands_take_the_place_of_proven_health():
    with pytest.raises(SystemExit):
        go_explore.parse_arguments(["a-run", "--errands", "--proven-health"])


def random_finds(rng, times):
    """Saves offered at three places, energy and missiles hardly ever tied."""
    return [(SPOT[:3] + (int(x), 5), (energy, missiles, 0, room, kraid)) for x, energy, missiles, room, kraid
            in zip(rng.integers(0, 3, times), rng.integers(0, 10**6, times).tolist(), rng.integers(0, 10**6, times).tolist(),
                   rng.integers(0, 3, times).tolist(), rng.integers(0, 2, times).tolist())]


def asked_anew(a):
    """The foremost of every place."""
    return {here[k] for here in a.index.values() for k in keep.foremost([a.visit(i) for i in here], a.hoard_list)}


@pytest.mark.parametrize("seed", range(20))
def test_ordinary_tries_see_the_saves_todays_rule_would_leave_with_the_tries_they_had_there(seed):
    rng = np.random.default_rng(seed)
    today, ours = (Archive(states=Store(None), keep_rule=rule, hoard_list=LIST) for rule in (keep.RULE, keep.FOR_ERRANDS))
    seen = lambda a, rows: {(a.places[i], a.holdings[i]): a.attention.times_chosen[i] for i in rows}
    slept = 0
    for place, held in random_finds(rng, 60):
        for a in (today, ours):
            a.offer(place, b"", held)
            for i in asked_anew(a):
                a.chosen(i, int(a.holdings[i][0]) % 5)
        assert seen(ours, asked_anew(ours)) == seen(today, np.flatnonzero(today.active.view()).tolist())
        slept += len(asked_anew(ours)) < np.count_nonzero(ours.active.view())
    assert slept  # else nothing was tested


@pytest.mark.parametrize("seed", range(10))
def test_who_is_foremost_is_remembered_as_if_asked_anew(seed):
    rng = np.random.default_rng(seed)
    a = Archive(states=Store(None), keep_rule=keep.FOR_ERRANDS, hoard_list=LIST)
    foremost = Choice(a, errands=True).foremost
    for turn, (place, held) in enumerate(random_finds(rng, 80)):
        a.offer(place, b"", held)
        if turn % 7 == 6:
            a.prune(int(rng.choice(np.flatnonzero(a.active.view()))))
        if turn % 20 == 19:  # missiles are proven, or no longer
            marks = {"263"} if turn % 40 == 19 else {"263", "4217"}
            anew = hoard.marked(LIST, marks)
            live = np.flatnonzero(a.active.view()).tolist()
            a.rehoard(anew, [[a.holdings[i][hoard.entries(anew).index(e)] for e in hoard.read_anew(a.hoard_list, anew)] for i in live])
        if rng.random() < 0.5:
            assert set(foremost.among(np.flatnonzero(a.active.view())).tolist()) == asked_anew(a)


def test_only_errands_start_from_the_strong_save_with_less_room_and_it_takes_nothing_from_its_place():
    weak, strong, elsewhere = (3, 50, 0, 100, 1), (56, 79, 0, 95, 1), SPOT[:3] + (90, 5)
    a = Archive(states=Store(None), keep_rule=keep.FOR_ERRANDS, hoard_list=LIST)
    for place, held in ((SPOT, weak), (SPOT, strong), (elsewhere, weak)):
        a.offer(place, b"", held)
    choice, rng = Choice(a, errands=True), np.random.default_rng(0)
    picked = np.bincount([choice.pick_by_weight(rng) for _ in range(3000)], minlength=3) / 3000
    alone = Choice(a).weights(np.array([0, 2]))
    assert picked[1] == 0 and picked[0] == pytest.approx(alone[0] / alone.sum(), abs=0.03)
    assert not choice.on_errand and a.active[1]
