"""--thin-interior: a save whose 4 grid neighbours each hold a live save covering it is retired, and its place stays visited."""
from archive import Archive
from go_explore import thin_interior
from nes import scroll_neighbours
from routes import ROOT
from states import Store

CENTRE = ("scroll", 0, 0, 2, 2)


def grid(held_at_centre=(0,), width=3, visited=False):
    """A width x 3 block of 16 px places with a save each, all holding (0,) but the centre, each 5 steps from the start."""
    a = Archive(states=Store(None), thin_grain=1, thin_visited=visited)
    a.hoard_list = "4217"
    for x in range(1, width + 1):
        for y in (1, 2, 3):
            a.offer(("scroll", 0, 0, x, y), b"", held_at_centre if (x, y) == (2, 2) else (0,), path=a.routes.add(ROOT, bytes(5)))
    return a


def live_places(a):
    return {a.places[i] for i, alive in enumerate(a.active.view()) if alive}


def test_neighbours_are_one_cell_over_on_whatever_screen_that_is():
    assert scroll_neighbours(("scroll", 0, 0, 15, 3)) == [("scroll", 0, 0, 14, 3), ("scroll", 1, 0, 16, 3), ("scroll", 0, 0, 15, 2), ("scroll", 0, 0, 15, 4)]
    assert scroll_neighbours(("scroll", 0, 0, 31, 0), 0.5)[1] == ("scroll", 1, 0, 32, 0)
    assert scroll_neighbours(("scroll", 0, 0, 1, 1, ("items",)))[0] == ("scroll", 0, 0, 0, 1, ("items",))


def test_only_a_save_between_saves_is_thinned():
    a = grid()
    assert thin_interior(a, range(9)) == 1
    assert CENTRE not in live_places(a) and len(live_places(a)) == 8
    assert thin_interior(a, range(9)) == 0  # its neighbours now border an empty place


def test_live_neighbours_thin_every_other_place_and_visited_ones_the_whole_interior():
    assert thin_interior(grid(width=4), range(12)) == 1
    hollowed = grid(width=4, visited=True)
    assert thin_interior(hollowed, range(12)) == 2
    assert live_places(hollowed) == {("scroll", 0, 0, x, y) for x in range(1, 5) for y in (1, 3)} | {("scroll", 0, 0, x, 2) for x in (1, 4)}


def test_a_save_healthier_than_its_neighbours_stays():
    a = grid(held_at_centre=(1,))
    assert thin_interior(a, range(9)) == 0


def test_a_thinned_place_stays_visited():
    a = grid()
    thin_interior(a, range(9))
    places = len(a.index)
    assert a.offer(CENTRE, b"", (0,), path=a.routes.add(ROOT, bytes(5))) is None  # the same save again is turned away
    # A shorter path to the same doesn't bring it back either (it did: 77.6K thinned for 17K fewer live saves at 4 px).
    assert a.offer(CENTRE, b"", (0,), path=a.routes.add(ROOT, bytes(1))) is None
    assert len(a.index) == places
    assert a.offer(CENTRE, b"", (1,)) == "better"  # only one holding more is kept, and it is no new place
    assert thin_interior(a, [len(a.places) - 1]) == 0  # healthier than its neighbours
