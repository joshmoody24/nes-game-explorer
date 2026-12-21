"""Kinds (GameProfile.kind): saves holding the same at a place compete (the shortest path wins) only within one kind."""
from explorers import keep_unless_beaten
from archive import Archive
import keep
from keep import Visit, beats
from states import Store

A = ("scroll", 3, 4, 50, 60)


def test_holding_the_same_a_shorter_path_beats_only_its_own_kind_and_holding_more_beats_every_kind():
    assert beats(Visit((4,), 10, 7), Visit((4,), 20, 7)) and not beats(Visit((4,), 10, 7), Visit((4,), 20, 8))
    assert beats(Visit((5,), 30, 7), Visit((4,), 20, 8)) and not beats(Visit((4,), 20, 8), Visit((5,), 30, 7))


def test_the_archive_keeps_a_save_of_each_kind_until_one_holding_more_comes():
    # By the rule runs before Dec 19 kept saves by: from then on saves holding the same compete whatever their kind, as
    # all NES saves are of one kind (nes.copy_kind).
    archive = Archive(states=Store(None), keep_rule=keep.UNBEATEN)
    shorter, longer = (archive.routes.add(-1, bytes(n)) for n in (5, 50))
    assert archive.offer(A, b"state", (4,), path=shorter, copy_kind=1)
    assert archive.offer(A, b"state", (4,), path=longer, copy_kind=2)  # longer, but another kind: kept beside it
    assert not archive.offer(A, b"state", (4,), path=longer, copy_kind=1)  # a longer copy of kind 1
    assert sum(archive.active) == 2
    assert archive.offer(A, b"state", (5,), path=longer, copy_kind=3)
    assert list(archive.active) == [False, False, True]


def test_a_try_keeps_the_shortest_copy_per_kind_at_a_place():
    found = {}
    assert keep_unless_beaten(found, {}, A, 1, ("s", 10, (4,), (0, 0), False))
    assert not keep_unless_beaten(found, {}, A, 1, ("s", 11, (4,), (0, 0), False))
    assert keep_unless_beaten(found, {}, A, 2, ("s", 12, (4,), (0, 0), False))
    assert not keep_unless_beaten(found, {A: [Visit((4,), 3, 2)]}, A, 2, ("s", 13, (4,), (0, 0), False))  # the archive's shorter copy
    assert sorted(found) == [(A, 1), (A, 2)]


def test_a_try_keeps_every_visit_at_a_place_that_none_beats_and_drops_the_ones_a_later_visit_beats():
    found = {}
    assert keep_unless_beaten(found, {}, A, 0, ("five missiles", 10, (5, 30), (0, 0), False))
    assert keep_unless_beaten(found, {}, A, 0, ("more energy", 20, (4, 99), (0, 0), False))  # neither beats the other: both
    assert [f[0] for f in found[A, 0]] == ["five missiles", "more energy"]
    assert keep_unless_beaten(found, {}, A, 0, ("both", 30, (5, 99), (0, 0), False))  # beats both
    assert [f[0] for f in found[A, 0]] == ["both"]
