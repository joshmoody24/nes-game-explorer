"""--pair-fresh: a save's choice weight falls with the tries started from the least tried (item entry, room) pair it is
of (choice.Crowds.least_pair_tries), as it does with its own tries (choice.tries_penalty)."""
import numpy as np
import pytest

import go_explore
from archive import Archive
from choice import Choice, tries_penalty
from states import Store
from value import Value

LIST = "4216&1,4216&2,4217"
MANY = 10_000


def spot(room, x):
    return ("scroll", room, 1, 256 * room + x, 17)


def world():
    """Room 1: save 0 holds the old item and has had MANY tries; save 1 holds it too, save 2 the new item as well, and
    save 3 nothing; none of those was tried. Room 2: save 4 holds the old item."""
    a = Archive(states=Store(None))
    a.hoard_list = LIST
    for x, held in enumerate([(1, 0, 0), (1, 0, 0), (1, 1, 0), (0, 0, 0)]):
        a.offer(spot(1, x), b"", held)
    a.offer(spot(2, 0), b"", (1, 0, 0))
    a.chosen(0, MANY)
    return a


def least(a):
    return a.crowds.least_pair_tries(np.arange(len(a.places))).tolist()


def weights(a, **options):
    return Choice(a, **options).weights(np.arange(len(a.places)))


def test_a_holder_of_an_untried_pair_outweighs_one_of_a_tried_pair_as_an_untried_save_does_a_tried_one_and_not_without_the_flag():
    a = world()
    assert least(a) == [MANY, MANY, 0, 0, 0]
    plain, fresh = weights(a), weights(a, pair_fresh=True)
    assert plain[1] == plain[2] == plain[3] == plain[4]
    assert fresh[2] / fresh[1] == pytest.approx(tries_penalty(0) / tries_penalty(MANY)) == pytest.approx(plain[2] / plain[0])
    assert (fresh / plain).tolist() == pytest.approx(tries_penalty(np.array(least(a))).tolist())
    assert fresh[2:].tolist() == plain[2:].tolist()  # a save of an untried pair weighs what it did: tries_penalty(0) is 1


def test_the_advantage_fades_as_tries_from_the_pair_add_up():
    a = world()
    a.offer(spot(1, 9), b"", (0, 1, 0))  # save 5: the new item alone
    for tries, total in ((99, 99), (MANY - 99, MANY)):
        a.chosen(5, tries)
        fresh = weights(a, pair_fresh=True)
        assert least(a)[2] == total and fresh[2] / fresh[1] == pytest.approx(tries_penalty(total) / tries_penalty(MANY))


def test_a_save_holding_nothing_is_of_its_rooms_pair_of_saves_holding_nothing():
    a = world()
    a.chosen(3, 7)
    a.offer(spot(1, 8), b"", (0, 0, 0))
    a.offer(spot(2, 8), b"", (0, 0, 0))
    assert least(a)[3:] == [7, 0, 7, 0]  # tries from the room's item holders are not its


def test_a_new_item_entry_makes_every_room_fresh_for_its_holders():
    a = Archive(states=Store(None))
    a.hoard_list = "4216&1,4217"
    for room in (1, 2):
        for x in (0, 1):
            a.offer(spot(room, x), b"", (1, 0))
        a.chosen(2 * room - 2, MANY)
    assert least(a) == [MANY] * 4
    a.rehoard(LIST, np.array([[0], [1], [0], [1]]))
    assert least(a) == [MANY, 0, MANY, 0]
    a.offer(spot(3, 0), b"", (1, 0, 0))
    a.chosen(4, MANY)
    a.offer(spot(3, 1), b"", (1, 1, 0), parent=1)  # carried to a room the old item's holders wore out
    assert least(a)[4:] == [MANY, 0]


def test_it_goes_with_the_other_options():
    a = world()
    a.debt_context = True
    for options in ({"give_up": 1000.0}, {"kit_share": 1.0, "bucket_share": 0.5, "outranked": 0.3}, {"value": Value(chance=False, off=True)}):
        assert (weights(a, pair_fresh=True, **options) / weights(a, **options)).tolist() == pytest.approx(tries_penalty(np.array(least(a))).tolist())
    policy = lambda *flags: go_explore.policy_of(go_explore.parse_arguments(["name", *flags])[0])
    assert not policy().pair_fresh
    assert policy("--pair-fresh", "--give-up", "3000", "--debt-context", "--kit-share", "1", "--rarity-scorecard", "--value-off").pair_fresh


def test_pair_power_sets_how_fast_a_tried_pair_fades():
    import choice
    assert choice.tries_penalty(99, 1.0) == 1 / 100
    assert choice.tries_penalty(99) == 1 / (100 ** choice.GAME.choice_power)
