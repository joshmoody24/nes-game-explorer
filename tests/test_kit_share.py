"""--kit-share: tries are shared across item sets before saves (choice.Crowds.kit_crowd)."""
import numpy as np
import pytest

import go_explore
from archive import Archive
from choice import Choice
from states import Store
from value import Value

LIST = "4216&1,4216&2,4217"
MANY, FEW = 1000, 10


def archive():
    """1,000 saves holding nothing and 10 holding an item, each at a place of its own."""
    a = Archive(states=Store(None))
    a.hoard_list = LIST
    for k in range(MANY + FEW):
        a.offer(("scroll", k, 1, 16 * k, 17), b"", (int(k >= MANY), 0, 0))
    return a


def totals(a, **options):
    weights = Choice(a, **options).weights(np.arange(len(a.places)))
    return weights[:MANY].sum(), weights[MANY:].sum()


def test_at_1_every_item_set_gets_the_same_total_at_a_half_a_square_root_split_and_at_0_nothing_changes():
    a = archive()
    rows = np.arange(len(a.places))
    assert (Choice(a, kit_share=0.0).weights(rows) == Choice(a).weights(rows)).all()
    plain, even, half = totals(a), totals(a, kit_share=1.0), totals(a, kit_share=0.5)
    assert plain[0] == pytest.approx(100 * plain[1])
    assert even[0] == pytest.approx(even[1])
    assert half[0] == pytest.approx(10 * half[1])


def test_the_count_follows_saves_retired_and_a_relearned_hoard_list():
    a = archive()
    a.retire(0)
    a.offer(("scroll", 0, 1, 0, 17), b"", (1, 1, 0))
    assert a.crowds.kit_crowd([1, MANY, len(a.places) - 1]).tolist() == [MANY - 1, FEW, 1]
    live = np.flatnonzero(a.active.view())
    a.rehoard("4216&1,4217", np.zeros((len(live), 0)))  # the second item leaves the list: its holder joins the first's
    assert a.crowds.kit_crowd([1, MANY, len(a.places) - 1]).tolist() == [MANY - 1, FEW + 1, FEW + 1]


def test_it_goes_with_give_up_and_a_value_that_is_off():
    a = archive()
    a.chosen(MANY, 1000)
    alone, both = totals(a, kit_share=1.0), totals(a, kit_share=1.0, give_up=1000.0, value=Value(chance=False, off=True))
    assert both[0] == pytest.approx(alone[0])
    assert both[1] < alone[1] and both[1] == pytest.approx(Choice(a, kit_share=1.0, give_up=1000.0).weights(np.arange(MANY, MANY + FEW)).sum())


def test_the_flag_is_off_by_default_and_goes_with_the_others_and_a_chunk_reports_the_leading_kits():
    policy = lambda *flags: go_explore.policy_of(go_explore.parse_arguments(["name", *flags])[0])
    assert policy().kit_share == 0
    assert policy("--kit-share", "0.5", "--give-up", "3000", "--dry-context", "--rarity-scorecard", "--value-off").kit_share == 0.5
    a = archive()
    a.offer(("scroll", 0, 1, 0, 17), b"", (1, 1, 0))
    a.offer(("scroll", 1, 1, 16, 17), b"", (0, 1, 0))
    assert go_explore.leading_kits(a.crowds) == (2, 3)
