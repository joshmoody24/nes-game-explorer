"""--keep-at-rest (keep.AT_REST_TOO): beside a healthier moving save, a place keeps one at rest holding the same items."""
import itertools
import os

import numpy as np

import game
import keep
from archive import Archive
from emulator import Emulator, button_mask
from explorers import ROM, Settings, at_rest, keep_unless_beaten
from keep import Visit
from states import Store

A = ("scroll", 3, 4, 50, 60)
LIST = "100,4216&1,4216&2"  # energy, then two item bits


def archive_of(rule, *offers):
    """An archive offered (energy, item bits, path length, at rest) at one place, and what it kept of them."""
    archive = Archive(states=Store(None), keep_rule=rule)
    archive.hoard_list = LIST
    offered = {}
    for energy, items, length, rests in offers:
        if archive.offer(A, b"state", (energy, items & 1, items & 2), path=archive.routes.add(-1, bytes(length)), at_rest=rests):
            offered[len(archive.places) - 1] = (energy, items, length, rests)
    return archive, [offered[i] for i in archive.index[A]]


def test_a_save_at_rest_stays_beside_a_healthier_or_shorter_moving_one_whichever_came_first():
    moving, resting = (50, 1, 10, False), (40, 1, 20, True)
    for offers in itertools.permutations([moving, resting]):
        assert set(archive_of(keep.AT_REST_TOO, *offers)[1]) == {moving, resting}
        assert set(archive_of(keep.RULE, *(o[:3] + (False,) for o in offers))[1]) == {moving}


def test_a_place_never_keeps_more_than_one_of_each_per_item_set():
    rng = np.random.default_rng(0)
    for _ in range(200):
        offers = [(int(rng.integers(5)), 1, int(rng.integers(1, 5)), bool(rng.integers(2))) for _ in range(12)]
        kept = archive_of(keep.AT_REST_TOO, *offers)[1]
        assert len(kept) <= 2 and sum(rests for *_, rests in kept) == any(rests for *_, rests in offers)
        assert max(energy for energy, *_ in kept) == max(energy for energy, *_ in offers)


def test_a_healthier_save_at_rest_is_enough_alone_and_more_items_beat_rest():
    assert archive_of(keep.AT_REST_TOO, (50, 1, 10, False), (60, 1, 20, True))[1] == [(60, 1, 20, True)]
    assert archive_of(keep.AT_REST_TOO, (50, 1, 10, True), (40, 3, 20, False))[1] == [(40, 3, 20, False)]


def test_a_try_sends_the_save_at_rest_its_place_lacks():
    known, resting = {A: [Visit((50,), 10, 0)]}, ("s", 20, (40,), (0, 0), True)
    assert not keep_unless_beaten({}, known, A, 0, resting[:-1] + (False,))
    assert keep_unless_beaten({}, known, A, 0, resting)
    assert not keep_unless_beaten({}, {A: [Visit((50,), 10, 0, True)]}, A, 0, resting)


def test_a_standing_player_is_at_rest_and_a_jumping_one_is_not():
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    settings = Settings(player_bytes="782,781", player_x_scrolled=True)
    emulator.load(game.current().start_game(emulator))
    emulator.run(0, 600)  # the start fanfare
    standing = emulator.save()
    emulator.run(button_mask("A"), 12)
    jumping = emulator.save()
    rests, frames = at_rest(emulator, standing, (0, 0), settings)
    assert rests and frames == 12 and emulator.save() == standing
    rests, frames = at_rest(emulator, jumping, (0, 0), settings)
    assert not rests and frames <= 4
