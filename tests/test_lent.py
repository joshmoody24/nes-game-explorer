"""lent.py: what a loan does and how much of it that takes, in a pretend room whose rules are known; and what it must not say."""
from types import SimpleNamespace

import numpy as np
import pytest

import asking
import lent
import workers
from controls import FRAMES_PER_STEP, button_mask
from moment import PRESSES

X, SHOTS, KEY, STATUE, LUCK, JUNK, ROOM, OVER, TIME = range(9)
RIGHT, LEFT, B = (button_mask(name) for name in ("RIGHT", "LEFT", "B"))
WALL = 3
HERE, BEHIND = ("room", 0, 0), ("room", 1, 0)
MOST = {f"{SHOTS}": 9, f"{KEY}&4": 1, f"{JUNK}": 7}


class House:
    """An emulator of one room with a wall on the right; rules(memory, held buttons) says what else a step does. A state is its memory."""
    def __init__(self, rules):
        self.rules, self.frames_run = rules, 0

    def load(self, state):
        self.now = np.frombuffer(state, np.uint8).copy()

    def save(self):
        return self.now.tobytes()

    def memory(self, state=None):
        return self.now if state is None else np.frombuffer(state, np.uint8)

    def state_offsets(self, values):
        return np.array(values)

    def run(self, held, frames):
        self.frames_run += frames
        self.now[LUCK] = (int(self.now[LUCK]) * 5 + 1 + held) % 256
        self.now[X] = np.clip(int(self.now[X]) + bool(held & RIGHT) - bool(held & LEFT), 0, WALL)
        self.rules(self.now, held)


class Moment:
    def __init__(self, state):
        self.state = state

    def press(self, button):
        emulator = workers.emulator()
        emulator.load(self.state)
        emulator.run(PRESSES[button], FRAMES_PER_STEP)
        return Moment(emulator.save())

    def place(self):
        return ("scroll", int(workers.emulator().memory(self.state)[ROOM]), 0, 0, 0)

    def lasts(self, test):
        return test(None), 180


def save(**own):
    memory = np.zeros(16, np.uint8)
    for name, value in own.items():
        memory[globals()[name]] = value
    return memory.tobytes(), None


@pytest.fixture
def found(monkeypatch):
    """What lent.openings says of a room by its rules: {what: what was lent}."""
    monkeypatch.setattr(asking, "probe_input", lambda emulator, state: (10 ** 9 * (np.frombuffer(state, np.uint8)[OVER] == 0), True))
    monkeypatch.setattr(lent, "Moment", SimpleNamespace(of=lambda state, *_: Moment(state)))
    monkeypatch.setattr(lent, "STEPS", 40)
    monkeypatch.setattr(asking, "STEPS", 40)
    monkeypatch.setattr(asking, "LOOK", 5)

    def asked(rules, saves=tuple(save(LUCK=k) for k in range(12)), most=10 ** 6, stood_in=(HERE,), still=(STATUE, KEY)):
        emulator = House(rules)
        monkeypatch.setattr(workers, "emulator", lambda: emulator)
        bits = np.array([255 * (byte in still) for byte in range(16)], np.uint8)
        lines, tries = lent.openings(asking.Known(bits, np.zeros(16, np.uint8), MOST), np.random.default_rng(1), most, HERE, saves, bits, (frozenset(stood_in), None, {}))
        assert emulator.frames_run <= most
        return {line.what: line.lent for line in lines}
    return asked


def opens(needs):
    """The wall lets her through where B is pressed at it and needs(memory) holds."""
    def rules(memory, held):
        if held & B and memory[X] == WALL and needs(memory):
            memory[ROOM] = 1
    return rules


def test_a_wall_says_all_it_needs_and_how_much_and_no_more(found):
    assert found(opens(lambda m: m[SHOTS] >= 5 and m[KEY] & 4)) == {("room", BEHIND): {f"{SHOTS}": 5, f"{KEY}&4": 1}}


def test_what_a_kill_changes_elsewhere_is_found_by_lending_the_kill(found):
    def statue(memory, held):
        if memory[KEY] & 4:
            memory[STATUE] |= 2
    assert found(statue) == {("bit", STATUE, 2, 2): {f"{KEY}&4": 1}}


def test_a_wall_open_to_all_or_to_nobody_says_nothing(found):
    assert found(opens(lambda m: True)) == found(opens(lambda m: False)) == {}


def test_a_known_room_is_no_news(found):
    assert found(opens(lambda m: m[SHOTS]), stood_in=(HERE, BEHIND)) == {}


def test_who_has_it_is_lent_nothing(found):
    """Where all hold the most, a loan is no loan."""
    assert found(opens(lambda m: m[SHOTS]), saves=[save(SHOTS=9, KEY=4, JUNK=7, LUCK=k) for k in range(12)]) == {}


def test_only_the_lent_bits_are_no_news_not_the_rest_of_their_byte(found):
    def second_key(memory, held):
        if memory[SHOTS] >= 2:
            memory[KEY] |= 8
    assert found(second_key) == {("bit", KEY, 8, 8): {f"{SHOTS}": 2}}


def test_what_goes_away_again_or_ends_the_game_is_no_news(found):
    def blinks(memory, held):
        memory[TIME] += 1
        memory[STATUE] = 2 * (memory[SHOTS] > 0 and memory[TIME] < 43)
    def ends(memory, held):
        if memory[SHOTS]:
            memory[STATUE], memory[OVER] = 2, 1
    assert found(blinks) == found(ends) == {}


def test_a_loan_that_carries_her_off_by_itself_is_no_way(found):
    def carried(memory, held):
        if memory[JUNK]:
            memory[ROOM] = 1
    assert found(carried) == {}


def test_what_won_once_by_luck_is_no_line(found):
    opened = []
    def once(memory, held):
        if memory[SHOTS] and held & B and memory[X] == WALL and (len(opened) < 4):
            opened.append(1)
            memory[ROOM] = 1
    assert found(once, most=10 ** 6) == {}
