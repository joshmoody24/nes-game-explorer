"""--map-layers: where a cut leads (layers; FINDINGS, Dec 22)."""
import numpy as np
import pytest

import go_explore
from explorers import Settings
from layers import PATCH, Arrivals, Cuts
from same_screen import SYSTEM_RAM
from test_mend_map import learned, memory, nametable

SETTLE, HERE, BLANK = 3, (512, -176), bytes(2048)


class Try:
    """A try's Cuts, played by hand: what each picture leads to."""

    def __init__(self, arrivals, byte, picture, screen, position, first=False):
        self.rng, self.position, self.length = np.random.default_rng(0), position, 100
        self.cuts = Cuts(arrivals, byte, SETTLE, memory(screen, self.rng), nametable(picture), position, (0, 0), first)

    def show(self, picture, screen, blank=False, camera_moved=False, lost=False):
        """The picture (after a blank screen) until it is at rest; what that rest says."""
        steps = [BLANK] * blank + [nametable(picture)] * (SETTLE + 1)
        still = 0 if camera_moved else 50
        for k, table in enumerate(steps):
            self.length += 1
            moving = camera_moved and k == 0
            still = 0 if moving else still + 1
            self.cuts.see(table, (0, 0), moving, self.length)
            if self.cuts.resting(still):
                led = self.cuts.rest(memory(screen, self.rng), self.position, (0, 0), lost)
                self.position = led[0] if led and led[0] else self.position
                return led


@pytest.fixture
def byte():
    return learned(np.random.default_rng(0))


def test_a_cave_gets_a_patch_of_its_own_and_its_door_leads_back(byte):
    arrivals = Arrivals()
    one = Try(arrivals, byte, 1, 7, HERE)
    (cave, began), out = one.show(2, 7), None
    assert cave[1] >= PATCH and began == 101
    assert one.show(1, 7)[0] == HERE
    assert one.show(2, 7)[0] == cave
    # another try from a save inside knows the way out, and one from outside the way in
    assert Try(arrivals, byte, 2, 7, cave).show(1, 7)[0] == HERE
    assert Try(arrivals, byte, 1, 7, HERE).show(2, 7)[0] == cave


def test_caves_that_look_alike_under_different_screens_are_different_places(byte):
    arrivals = Arrivals()
    first = Try(arrivals, byte, 1, 7, HERE).show(2, 7)[0]
    second = Try(arrivals, byte, 3, 8, (1024, 0)).show(2, 8)[0]
    assert first != second


def test_a_level_that_starts_again_is_where_it_was(byte):
    arrivals = Arrivals()
    one = Try(arrivals, byte, 1, 7, (0, 0), first=True)
    assert one.show(4, 8, camera_moved=True) is None
    one.position = (576, 0)
    assert one.show(1, 7, blank=True, camera_moved=True)[0] == (0, 0)


def test_a_black_screen_with_a_few_words_is_no_place(byte):
    """Super Mario's "world, lives" screen between a death and the level: filed as the arrival, it put the level on a second patch."""
    arrivals = Arrivals()
    one = Try(arrivals, byte, 1, 7, (0, 0), first=True)
    one.position = (576, 0)
    words = bytes(200) + bytes(range(1, 51)) + bytes(1798)
    for step, table in enumerate([BLANK] + [words] * 20):
        one.cuts.see(table, (0, 0), step == 0, 100 + step)
        assert not one.cuts.resting(step)
    assert one.cuts.under_way() and one.show(1, 7)[0] == (0, 0)


def test_a_scroll_is_no_cut_and_a_small_change_in_place_neither(byte):
    one = Try(Arrivals(), byte, 1, 7, HERE)
    assert one.show(2, 8, camera_moved=True) is None and one.position == HERE
    tiles = bytearray(nametable(2))
    tiles[200:260] = bytes(60)
    for step in range(SETTLE + 1):
        one.cuts.see(bytes(tiles), (0, 0), False, 200 + step)
    assert one.cuts.resting(50) and one.cuts.rest(memory(8, one.rng), HERE, (0, 0), False) is None


def test_after_a_cut_a_worker_that_does_not_know_the_byte_cannot_tell():
    from same_screen import ScreenByte
    one = Try(Arrivals(), ScreenByte(), 1, 7, HERE)
    assert one.show(2, 7)[0] is None and one.cuts.cannot_tell


def test_a_lost_try_is_placed_by_a_known_arrival_only(byte):
    arrivals = Arrivals()
    cave = Try(arrivals, byte, 1, 7, HERE).show(2, 7)[0]
    known = len(arrivals.own)
    assert Try(arrivals, byte, 5, 9, (0, 0)).show(2, 7, blank=True, lost=True)[0] == cave
    assert Try(arrivals, byte, 5, 9, (0, 0)).show(6, 9, blank=True, lost=True)[0] is None and len(arrivals.own) == known


def test_the_main_process_order_wins_over_the_workers_own():
    arrivals = Arrivals()
    seen = np.zeros(960, np.uint8), np.zeros(SYSTEM_RAM, np.uint8)
    arrivals.note(*seen, (0, PATCH))
    mine = arrivals.own[0]
    arrivals.take([(mine[0], (0, 2 * PATCH)), mine])
    assert arrivals.own == [] and arrivals.find(*seen, 0) == (0, 2 * PATCH)


def test_it_is_off_by_default_and_needs_mend_map():
    assert not Settings().map_layers
    with pytest.raises(SystemExit):
        go_explore.parse_arguments(["a-run", "--map-layers"])
    assert go_explore.parse_arguments(["a-run", "--map-layers", "--mend-map"])[1].map_layers
