"""Choice (choice.py): which save each worker tries next; and what counts as a try finding something."""
import numpy as np
import pytest

from archive import Archive
import choice as choice_module
from choice import Choice
from dice import Dice
from finds import Taken, found_something
from states import Store

A, B, C = ("scroll", 0, 0, 1, 1), ("scroll", 0, 0, 1, 0), ("scroll", 0, 0, 5, 5)


def archive_of(places):
    archive = Archive(states=Store(None))
    for place in places:
        archive.offer(place, b"state", ())
    return archive


def test_a_pick_draws_live_saves_by_their_weights():
    choice = Choice(archive_of([A, B, C]))
    choice.archive.attention.times_chosen[0] = 10
    dice = Dice(0)
    rows = [choice.pick(dice) for _ in range(100)]  # one set of weights: picks raise times_chosen
    assert rows.count(0) < rows.count(1)  # the more tried save weighs less
    for row in (0, 1):
        choice.archive.retire(row)
    choice.cached = None
    assert {choice.pick(dice) for _ in range(20)} == {2}


def test_a_save_holding_more_than_the_one_it_beats_takes_over_its_tries_and_found_something():
    better = Taken(1, new=False, state=b"", memory=None, player=(None, None), step=0)
    from explorers import Settings
    from nes import holdings
    settings = Settings(hoard_list="4217")
    def missiles(n):
        memory = np.zeros(5000, np.uint8)
        memory[4217] = n
        return holdings(memory, settings)
    def archive_holding():
        archive = Archive(states=Store(None))
        archive.hoard_list = settings.hoard_list
        archive.offer(A, b"state", missiles(4))
        archive.attention.times_chosen[0] = 5
        return archive
    archive = archive_holding()
    assert archive.offer(A, b"state", missiles(5)) == "better"
    assert archive.attention.times_chosen[1] == 5
    assert found_something(archive, [better])
    archive = archive_holding()
    shorter = archive.routes.add(-1, [0])  # the first save's path length is unknown: any route is shorter
    assert archive.offer(A, b"state", missiles(4), path=shorter) == "better"  # the same holdings, shorter: holds no more
    assert archive.attention.times_chosen[1] == 5 and not found_something(archive, [better])


def test_a_save_beaten_again_and_again_passes_its_tries_on():
    from explorers import Settings
    from nes import holdings
    settings = Settings(hoard_list="4217")
    memory = np.zeros(5000, np.uint8)
    archive = Archive(states=Store(None))
    archive.hoard_list = settings.hoard_list
    archive.offer(A, b"state", holdings(memory, settings))
    archive.attention.times_chosen[0] = 3
    shorter = archive.routes.add(-1, [0])
    archive.offer(A, b"state", holdings(memory, settings), path=shorter)  # same holdings, shorter: takes over the tries
    assert archive.attention.times_chosen[1] == 3
    memory[4217] = 5
    archive.offer(A, b"state", holdings(memory, settings), path=shorter)  # beaten again: the tries pass on again
    assert archive.attention.times_chosen[2] == 3


def test_weights_are_the_plain_formulas_but_for_rounding_down():
    dice = Dice(5)
    archive = archive_of([("scroll", dice.below(12), dice.below(3), 16 * k, 0) for k in range(300)])
    for save in range(300):
        archive.attention.times_chosen[save] = dice.below(400)
        archive.looks.look_of[save] = dice.below(20) - 1
    rows = np.arange(300)
    tries, looks = archive.attention.times_chosen.at(rows), archive.looks.look_of.at(rows)
    share = np.array([(looks == look).sum() if look >= 0 else 1 for look in looks])
    plain = (1 + tries) ** -0.5 / share * (300 - np.arange(299, -1, -1)) / 300  # each at a place of its own, the last the youngest
    weights = Choice(archive).weights(rows)
    assert weights / weights.sum() == pytest.approx(plain / plain.sum(), rel=1e-3)


def test_more_live_saves_than_their_weights_can_be_summed_for_are_refused(monkeypatch):
    monkeypatch.setattr(choice_module, "MOST_SAVES", 2)
    with pytest.raises(ValueError, match="3 live saves"):
        Choice(archive_of([A, B, C])).pick(Dice(0))
