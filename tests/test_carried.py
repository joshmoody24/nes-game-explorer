"""--carried-items: a byte is an item when putting it back changes play wherever it's carried (carried.Carried)."""
from types import SimpleNamespace

import numpy as np
import pytest

import carried
import go_explore
import hoard
from carried import Carried

SWORD, FLAG, DULL = 0x300, 0x301, 0x302
HOME = ("room", 0, 0)


class Saves:
    """The parts of an Archive Carried reads."""

    def __init__(self, bytes_risen=(SWORD, FLAG, DULL)):
        self.tally = hoard.new_tally(np.zeros(0x2800, np.uint8))
        self.tally["steps"] = 10_000
        self.tally["up"][list(bytes_risen)] = 1
        self.tally["away"] = {HOME: np.ones(0x2800, bool)}
        self.places, self.active, self.states = [], np.zeros(0, bool), []

    def keep(self, knowledge, room, *held, parent=None):
        memory = np.zeros(0x2800, np.uint8)
        memory[list(held)] = 1
        self.places.append(room)
        self.active = np.append(self.active, True)
        self.states.append(memory)
        knowledge.kept(len(self.places) - 1, memory, room, parent)

    def state(self, i):
        return self.states[i]


@pytest.fixture
def saves(monkeypatch):
    """What each byte changes: the sword in every room, the flag at home only, the dull one nowhere."""
    held = Saves()
    monkeypatch.setattr(Carried, "changes", lambda self, i, b, played: b == SWORD or b == FLAG and held.places[i] == HOME)
    return held


def knowledge_of(saves, listed=(), staying=carried.MOST):
    """staying: how surely each byte stays, already."""
    known = Carried(saves, listed, SimpleNamespace(memory=lambda state: state))
    known.staying[:] = staying
    return known


def test_an_item_works_wherever_its_carried_and_a_flag_only_at_home(saves):
    known = knowledge_of(saves)
    for x in range(12):
        saves.keep(known, ("room", x, 0), SWORD, FLAG, DULL)
        if known.ripe:
            known.judge()
    assert known.items() == {SWORD}
    assert known.evidence.junk() == {FLAG, DULL} or known.evidence.verdict(DULL) == "junk"


def test_its_asked_as_soon_as_yeses_could_prove_it_and_not_before(saves):
    known = knowledge_of(saves)
    proving = known.needed(SWORD)
    for x in range(proving):
        assert not known.ripe
        saves.keep(known, ("room", x, 0), SWORD)
    assert known.ripe == {SWORD}
    changed, said = known.judge()
    assert changed and known.items() == {SWORD} and len(said) == 1


def test_a_room_answers_once(saves):
    """A flag's home, its save replaced again and again, would else prove the flag."""
    known = knowledge_of(saves)
    for _ in range(50):
        for x in range(4):
            saves.keep(known, ("room", x, 0), FLAG)
        if known.ripe:
            known.judge()
    assert np.max(known.evidence.odds[FLAG]) == pytest.approx(carried.CHANGED[True] + 3 * carried.CHANGED[False])


def test_a_retired_save_isnt_asked(saves):
    known = knowledge_of(saves)
    for x in range(known.needed(SWORD)):
        saves.keep(known, ("room", x, 0), SWORD)
    saves.active[0] = False
    assert known.judge() == (False, [])
    saves.keep(known, ("room", 0, 0), SWORD)
    assert known.judge()[0]


def test_a_resumed_run_keeps_its_items_and_knows_its_live_holders(saves):
    known = knowledge_of(saves)
    for x in range(6):
        saves.keep(known, ("room", x, 0), SWORD, DULL)
    again = knowledge_of(saves, {SWORD})
    assert again.items() == {SWORD}
    assert len(again.unasked[DULL]) == 6


def test_a_byte_that_rises_later_is_watched_from_its_first_rise(saves):
    late = 0x310
    known = knowledge_of(saves)
    saves.tally["up"][late] = 1
    saves.keep(known, HOME, late)
    assert list(known.unasked[late]) == [HOME]


def test_a_byte_whose_holders_dont_keep_it_isnt_asked_and_one_they_keep_is(saves):
    known = knowledge_of(saves, staying=0)
    before = np.zeros(0x2800, np.uint8)
    before[[SWORD, FLAG]] = 1, 2  # the flag is another value in each save
    asked = set()
    for k in range(200):
        saves.keep(known, ("room", k % 6, 0), SWORD, FLAG, parent=before)
        asked |= known.ripe
    assert asked == {SWORD}
    assert known.judge()[0] and known.items() == {SWORD}


def test_an_item_that_stops_staying_is_none(saves):
    """Zelda's byte 229 (Dec 22): proven at 1M frames, while it had seldom changed; by 4M it changed at 1 save in 7."""
    known = knowledge_of(saves, {SWORD})
    assert known.items() == {SWORD}
    saves.tally["up"][SWORD] = saves.tally["steps"] // 7
    known.watch()
    assert known.items() == set()


def test_a_byte_is_on_trial_from_its_first_rise_if_it_does_something_until_its_settled(saves):
    known = knowledge_of(saves)
    saves.keep(known, ("room", 5, 0), SWORD, FLAG, DULL)
    assert known.on_trial() == {SWORD}
    for x in range(12):
        saves.keep(known, ("room", x, 0), SWORD)
    known.judge()
    assert known.items() == {SWORD} and known.on_trial() == set()


def test_carried_items_is_off_by_default():
    assert not go_explore.policy_of(go_explore.parse_arguments(["a-run"])[0]).carried_items


def test_real_saves_metroids_items_change_play_and_its_pickup_log_does_not():
    """Real Metroid saves (cache/): each counts as a room of its own."""
    import glob
    import workers
    emulator, items, log = workers.emulator(), 4216, 4231
    states = []
    for path in sorted(glob.glob("cache/*.state")):
        try:
            memory = emulator.memory(state := open(path, "rb").read())
        except Exception:  # an older emulator's state
            continue
        if "autopsy" not in path and memory[items] and memory[log]:
            states.append(state)
    held = Saves((items, log))
    held.states, held.places, held.active = states, [("room", k, 0) for k in range(len(states))], np.ones(len(states), bool)
    known = Carried(held, (), emulator)
    known.staying[:] = carried.MOST
    for k, state in enumerate(states):
        known.note(k, emulator.memory(state), held.places[k])
    known.judge()
    assert known.items() == {items}
