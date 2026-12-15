"""--kind-by look: saves holding the same at a place are copies only when they show the same sprite look (GAME.kind)."""
import numpy as np

from explorers import Settings, keep_unless_beaten
from go_explore import Archive
from keep import Visit, beats
from nes import SPRITE_PAGE, kind
from states import Store

A = ("scroll", 3, 4, 50, 60)


def screen(*tiles):
    memory = np.zeros(0x800, np.uint8)
    oam = np.full((64, 4), 0xEF, np.uint8)  # every sprite parked off screen
    for k, tile in enumerate(tiles):
        oam[k] = (100, tile, 0, 8 * k)
    memory[SPRITE_PAGE] = oam.ravel()
    return memory


def test_a_dropped_item_on_screen_makes_another_kind_only_by_look():
    samus, with_drop = screen(1, 2), screen(1, 2, 20, 36)
    assert kind(samus, Settings()) == kind(with_drop, Settings()) == 0
    assert kind(samus, Settings(kind_by="look")) != kind(with_drop, Settings(kind_by="look"))
    assert kind(screen(1, 2), Settings(kind_by="look")) == kind(screen(2, 1, 1), Settings(kind_by="look"))  # a set of tiles


def test_holding_the_same_a_shorter_path_beats_only_its_own_kind_and_holding_more_beats_every_kind():
    assert beats(Visit((4,), 10, 7), Visit((4,), 20, 7)) and not beats(Visit((4,), 10, 7), Visit((4,), 20, 8))
    assert beats(Visit((5,), 30, 7), Visit((4,), 20, 8)) and not beats(Visit((4,), 20, 8), Visit((5,), 30, 7))


def test_the_archive_keeps_a_save_of_each_kind_until_one_holding_more_comes():
    archive = Archive(states=Store(None))
    shorter, longer = (archive.routes.add(-1, bytes(n)) for n in (5, 50))
    assert archive.offer(A, b"state", (4,), path=shorter, kind=1)
    assert archive.offer(A, b"state", (4,), path=longer, kind=2)  # longer, but another kind: kept beside it
    assert not archive.offer(A, b"state", (4,), path=longer, kind=1)  # a longer copy of kind 1
    assert sum(archive.active) == 2
    assert archive.offer(A, b"state", (5,), path=longer, kind=3)
    assert list(archive.active) == [False, False, True]


def test_a_try_keeps_one_visit_per_kind_at_a_place():
    found = {}
    assert keep_unless_beaten(found, {}, A, 1, ("s", 10, (4,), (0, 0)))
    assert not keep_unless_beaten(found, {}, A, 1, ("s", 11, (4,), (0, 0)))
    assert keep_unless_beaten(found, {}, A, 2, ("s", 12, (4,), (0, 0)))
    assert not keep_unless_beaten(found, {A: [Visit((4,), 3, 2)]}, A, 2, ("s", 13, (4,), (0, 0)))  # the archive's shorter copy
    assert sorted(found) == [(A, 1), (A, 2)]


def test_every_kind_rule_gives_one_kind_to_one_memory():
    for name in ("", "look", "placebo"):
        assert kind(screen(1, 2), Settings(kind_by=name)) == kind(screen(1, 2), Settings(kind_by=name))
