"""Room anchors (explorers.recognise), flips back onto the screen just left (explorers.flipped)."""
from archive import Archive


def test_a_workers_far_first_sighting_makes_the_look_ambiguous_for_all():
    archive = Archive()
    archive.adopt_anchor(123, (0, 0))
    archive.adopt_anchor(123, (4096, 0))  # another worker saw it 16 screens away before syncing
    assert archive.anchors[123] is None
    assert archive.anchor_log[-1] == (123, None)  # what workers sync


def test_a_near_sighting_keeps_the_first():
    archive = Archive()
    archive.adopt_anchor(123, (0, 0))
    archive.adopt_anchor(123, (200, 240))
    assert archive.anchors[123] == (0, 0) and archive.anchor_log == [(123, (0, 0))]
    archive.adopt_anchor(123, (0, 250))  # more than a screen (240 px) down
    assert archive.anchors[123] is None


def test_a_flip_carries_the_player_across_while_a_scroll_follows_them():
    from explorers import flipped
    assert flipped((-256, 0), (240, 0))  # Zelda: off the left edge, in at the right
    assert flipped((0, 240), (0, -200))  # down a screen
    assert not flipped((-256, 0), (0, 0))  # a scrolling corridor: the camera follows the player
    assert not flipped((-64, 0), (60, 0))  # the camera catching up: less than half a screen
    assert not flipped((-256, 0), (-240, 0))  # carried the same way as the camera



def test_a_lost_try_places_a_new_look_only_where_the_player_responds():
    from explorers import recognise
    anchors, noted = {}, {}
    assert recognise(anchors, noted, 7, (500, 0), (0, 0), True, True, lambda: False) == ((500, 0), True)
    assert anchors == {} and noted == {}  # a menu-like screen: nothing noted, still lost
    assert recognise(anchors, noted, 7, (500, 0), (0, 0), True, True, lambda: True) == ((500, 0), False)
    assert anchors == {7: (500, 0)}


def test_the_player_bytes_respond_in_play_but_not_at_the_title():
    import os
    import numpy as np
    from contingency import in_play
    from emulator import Emulator
    from explorers import ROM, Settings, player_responds
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    settings = Settings(player_bytes="782,781")  # Metroid's x, y (contingency.player_bytes picks them)
    emulator.run(frames=600)
    assert not player_responds(emulator, emulator.save(), settings)
    assert player_responds(emulator, in_play(emulator, emulator.save(), np.random.default_rng(0)), settings)
