"""finds.take_in: what a try found, on its way into the archive."""
from types import SimpleNamespace

import numpy as np
import pytest

import explorers
import finds
import hoard
from archive import Archive
from explorers import Settings
from routes import ROOT
from packing import Packer
from states import Store

BEGUN, RESPAWNED_AT = 7, 2  # the start's path; the step, from 0, at which a known look placed the try anew
EMULATOR = SimpleNamespace(memory=lambda state: np.frombuffer(state, np.uint8), scroll=lambda state: (0, 0))
STATE, PACKED = bytes(5000), Packer().pack(bytes(5000))


def place(k):
    return "scroll", k, 0, 16 * k, 0


def begun(respawned=0):
    archive = Archive(states=Store(None), tally=hoard.new_tally(EMULATOR.memory(STATE)))
    archive.offer(place(0), STATE, (), path=archive.routes.add(ROOT, bytes(BEGUN)), respawned=respawned)
    return archive


def tried(steps, respawned_at=None, same_place=False):
    """A try from save 0 with a find after each of steps (how many were played)."""
    found = [((place(1 if same_place else k), 0), (PACKED, BEGUN + k, (), (0, 0), None)) for k in steps]
    return SimpleNamespace(start=0, candidates=found, actions=bytes(range(10)), hoard_list="", style=None, respawned_at=respawned_at)


@pytest.mark.parametrize("line, at, marks", [(0, None, [0] * 4), (0, RESPAWNED_AT, [0, 0, 2, 2]), (1, None, [1] * 4), (2, None, [1] * 4), (1, RESPAWNED_AT, [1, 1, 2, 2]), (2, RESPAWNED_AT, [1, 1, 2, 2])])
def test_a_find_carries_a_respawn_from_the_step_that_placed_the_try_anew_or_from_its_start(line, at, marks):
    archive = begun(respawned=line)
    taken = finds.take_in(archive, EMULATOR, Settings(), tried((1, 2, 3, 4), respawned_at=at))
    assert [archive.respawned[save.index] for save in taken] == marks


def test_a_try_is_described_with_its_looks_and_the_hoard_list_it_was_played_by(monkeypatch):
    """By the list take_in knows whether a relearn came between and what was held must be read again."""
    monkeypatch.setattr(explorers, "CONSOLE", SimpleNamespace(sprite_look=lambda memory: ("look", memory)))
    emulator = SimpleNamespace(view=lambda state: state)
    segment = SimpleNamespace(candidates={(place(1), 0): [(b"a", 3, (5,), (0, 0)), (b"b", 4, (6,), (1, 0))]}, hoard_list="")
    explorers.describe_finds(segment, emulator, Settings(hoard_list="9"), SimpleNamespace(pack=lambda state: b"packed " + state))
    assert segment.hoard_list == "9" and segment.candidates == [((place(1), 0), (b"packed a", 3, (5,), (0, 0), ("look", b"a"))), ((place(1), 0), (b"packed b", 4, (6,), (1, 0), ("look", b"b")))]


def test_a_finds_route_is_its_starts_and_the_buttons_up_to_its_step():
    archive = begun()
    for save in finds.take_in(archive, EMULATOR, Settings(), tried((1, 4))):
        assert bytes(archive.routes.buttons(archive.paths[save.index])) == bytes(BEGUN) + bytes(range(save.step + 1))


def test_each_kept_find_is_noted_while_it_is_the_newest_save_and_a_turned_away_one_never():
    archive, noted = begun(), []
    taken = finds.take_in(archive, EMULATOR, Settings(), tried((4, 2, 3), same_place=True), lambda save: noted.append((save.index, len(archive.places) - 1, archive.active[save.index])))
    assert noted == [(1, 1, True), (2, 2, True)] and [(save.index, save.new) for save in taken] == [(1, True), (2, False)]
    assert not archive.active[1]  # the shorter path of the same try beat it


def test_a_find_tells_where_the_player_is_not_the_camera():
    memory = bytearray(STATE)
    memory[7], memory[9] = 100, 60
    try_ = tried((1,))
    try_.candidates = [(key, (Packer().pack(bytes(memory)), *find[1:])) for key, find in try_.candidates]
    save, = finds.take_in(begun(), EMULATOR, Settings(player_bytes="7,9"), try_)
    assert save.player == (100, 60)


@pytest.mark.parametrize("handed", [None, PACKED], ids=["read from the archive", "handed over"])
@pytest.mark.parametrize("retired", [False, True])
def test_a_kept_find_is_a_step_from_its_starts_memory_unless_the_start_is_retired(handed, retired):
    archive, try_ = begun(), tried((1,))
    try_.candidates = [(key, (Packer().pack(b"\0" * 5 + b"\1" + STATE[6:]), *find[1:])) for key, find in try_.candidates]
    if retired:
        archive.retire(0)
    assert finds.take_in(archive, EMULATOR, Settings(), try_, start_state=handed)
    assert (archive.tally["steps"], archive.tally["up"][5], archive.tally["up"].sum()) == ((0, 0, 0) if retired else (1, 1, 1))
