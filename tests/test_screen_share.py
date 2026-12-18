"""--screen-share: every screen x item set draws the same share of picks, however many saves it holds."""
import numpy as np
import pytest

from archive import Archive
from choice import Choice
from states import Store


def archive():
    a = Archive(states=Store(None))
    a.hoard_list = "4217"
    return a


def test_a_crowded_screen_draws_no_more_picks_than_a_lone_save_on_another():
    a = archive()
    for k in range(9):  # nine places on screen (1, 1)
        a.offer(("scroll", 1, 1, 16 + k, 17), b"", (0, 0))
    a.offer(("scroll", 2, 1, 33, 17), b"", (0, 0))  # one on screen (2, 1)
    rows = np.arange(len(a.places))
    plain, shared = Choice(a).weights(rows), Choice(a, screen_share=True).weights(rows)
    assert plain[:9].sum() == pytest.approx(9 * plain[9])
    assert shared[:9].sum() == pytest.approx(shared[9])


def test_a_save_off_the_scroll_map_is_a_screen_of_its_own():
    a = archive()
    a.offer(("title", 0), b"", (0, 0))
    a.offer(("title", 1), b"", (0, 0))
    a.offer(("scroll", 1, 1, 16, 17), b"", (0, 0))
    rows = np.arange(len(a.places))
    assert np.allclose(Choice(a, screen_share=True).weights(rows), Choice(a).weights(rows))


def test_block_tries_prefer_a_new_block_over_a_well_tried_one_however_its_saves_were_tried():
    a = archive()
    for k in range(4):  # four places in one block (x 16-19), each tried 25 times
        a.offer(("scroll", 1, 1, 16 + k, 17), b"", (0, 0))
        a.chosen(k, 25)
    a.offer(("scroll", 1, 1, 24, 17), b"", (0, 0))  # a new block on the same screen, untried
    rows = np.arange(len(a.places))
    plain, blocks = Choice(a).weights(rows), Choice(a, block_tries=True).weights(rows)
    assert blocks[4] / blocks[:4].sum() == pytest.approx((1 + 100) ** 0.5)
    assert blocks[4] / blocks[:4].sum() > plain[4] / plain[:4].sum()


def test_a_measures_records_in_a_room_are_one_block():
    a = archive()
    for value in range(4):  # one measure's records in one room, each tried 25 times
        a.offer(("record", ("room", 4, 10), 1067, value), b"", (0, 0))
        a.chosen(value, 25)
    a.offer(("record", ("room", 4, 10), 1083, 0), b"", (0, 0))  # another measure: a new block
    rows = np.arange(len(a.places))
    weights = Choice(a, block_tries=True).block_weights(rows)
    assert weights[4] == pytest.approx(1.0) and weights[:4].sum() < 0.15  # the tried measure is one block, ~1 / sqrt(1 + its tries)
