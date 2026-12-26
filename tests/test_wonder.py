"""wonder.py: what it finds and what it must not say, in a pretend house whose rules are known; and with nothing told in the tiny game's boss room."""
import functools
import os
from types import SimpleNamespace
from typing import NamedTuple

import numpy as np
import pytest

import wonder
import workers
from controls import button_mask
from emulator import Emulator
from explorers import Settings
from facts import Wonder
from moment import PRESSES
from tests.test_tiny import ENDING, LINE, press
from tiny import build

X, SHOTS, KEY, HEALTH, DEAD, LUCK, STATUE, JUNK, ROOM = range(9)
RIGHT, LEFT, B = (button_mask(name) for name in ("RIGHT", "LEFT", "B"))
WALL = 3
HERE, BEHIND, FAR = (("room", at, 0) for at in (0, 1, 7))
CARRIED = {f"{SHOTS}": 9, f"{KEY}&4": 1}
SETTINGS = object()


class House(NamedTuple):
    """A room with a wall on the right and a foe on the left; B tries either, and maybe something else besides. A state is its memory."""
    state: bytes
    rules: SimpleNamespace
    _state = property(lambda self: self.state)

    def memory(self):
        return np.frombuffer(self._state, np.uint8)

    def press(self, button):
        workers.emulator().frames_run += wonder.FRAMES_PER_STEP
        m, held = self.memory().copy(), PRESSES[button]
        m[LUCK] = (int(m[LUCK]) * 5 + 1 + button) % 256
        if held & B and m[X] == WALL and self.rules.opens(m):
            m[ROOM] = BEHIND[1]
        if held & B and m[X] == m[ROOM] == 0 and m[HEALTH] and self.rules.hurts(m):
            m[HEALTH] -= 1
            m[DEAD] |= 2 * (m[HEALTH] == 0)
        if held & (RIGHT | LEFT):
            m[X] = np.clip(int(m[X]) + (1 if held & RIGHT else -1), 0, WALL)
        if held & B:
            self.rules.also(m)
        self.rules.always(m)
        return self._replace(state=m.tobytes())

    def changed(self, values):
        m = self.memory().copy()
        m[list(values)] = list(values.values())
        return self._replace(state=m.tobytes())

    def place(self):
        return ("scroll", int(self.memory()[ROOM]), 0, 0, 0)

    def lasts(self, test):
        return test(self.memory()), 180


def save(**own):
    memory = np.zeros(16, np.uint8)
    for name, value in own.items():
        memory[globals()[name]] = value
    return memory.tobytes()


no = lambda memory: False


@pytest.fixture
def house(monkeypatch):
    """A room to wonder about and what the run knows, by the house's rules."""
    emulator = SimpleNamespace(frames_run=0, memory=lambda state: np.frombuffer(state, np.uint8))
    monkeypatch.setattr(workers, "emulator", lambda: emulator)
    monkeypatch.setattr(wonder, "probe_input", lambda emulator, state: (10 ** 9 * (np.frombuffer(state, np.uint8)[JUNK] != 99), True))
    monkeypatch.setattr(wonder, "STEPS", 30)
    monkeypatch.setattr(wonder, "LOOK", 5)
    monkeypatch.setattr(wonder, "PIECE", 200_000)

    def falls(run, moment, buttons):
        foe = np.arange(16) == HEALTH
        return foe, ~foe, functools.reduce(House.press, map(int, buttons), moment).memory()
    monkeypatch.setattr(wonder, "while_she_stays", falls)

    def built(opens=no, hurts=no, also=no, always=no, own=lambda k: {}, foe=60, far_foe=60, still=range(16)):
        rules = SimpleNamespace(opens=opens, hurts=hurts, also=also, always=always)
        monkeypatch.setattr(wonder, "Moment", SimpleNamespace(of=lambda state, *_: House(state, rules)))
        saves = [(save(HEALTH=foe, LUCK=k, **own(k)), None) for k in range(12)]
        fars = [(save(HEALTH=far_foe, LUCK=k, ROOM=7), None) for k in range(12)]
        bits = np.array([255 * (byte in still and byte not in (X, LUCK, HEALTH, ROOM, SHOTS)) for byte in range(16)], np.uint8)
        return wonder.Run(frozenset({HERE, FAR}), bits, np.zeros(16, np.uint8), CARRIED, SETTINGS, {}), wonder.Room(HERE, saves, fars)
    return built


def asked(house, seed=1):
    """The lines of one asking of one piece."""
    run, room = house
    began = workers.emulator().frames_run
    piece = wonder.gathered(run, (room, seed))
    lines, doubtful, frames = wonder.checked(run, seed, wonder.together(room, [piece], set()))
    assert piece[3] + frames == workers.emulator().frames_run - began  # all it played is on the bill
    assert frames <= 1.01 * piece[3]
    return {line.what: (line.lent, line.low) for line in lines}


DIES = ("bit", DEAD, 2, 2)
THROUGH = ("room", BEHIND)


def test_a_wall_says_all_it_needs_and_how_much_and_no_more(house):
    assert asked(house(opens=lambda m: m[SHOTS] >= 5 and m[KEY] & 4)) == {THROUGH: ({f"{SHOTS}": 5, f"{KEY}&4": 1}, ())}


def test_a_room_with_nothing_to_find_says_nothing(house):
    assert asked(house()) == {}


def test_a_foe_too_strong_is_found_by_his_health(house):
    """Nobody lands sixty hits in a try."""
    assert asked(house(hurts=lambda m: m[LUCK] % 8 == 0)) == {DIES: ({}, (HEALTH,))}


def test_a_foe_who_wants_both_is_found_with_both(house):
    """Kraid: neither the missiles nor a low health alone killed him."""
    assert asked(house(hurts=lambda m: m[SHOTS] >= 5 and m[LUCK] % 8 == 0)) == {DIES: ({f"{SHOTS}": 5}, (HEALTH,))}


def test_what_comes_without_the_change_is_no_line(house):
    assert asked(house(opens=lambda m: True, also=lambda m: m.__setitem__(STATUE, m[LUCK] % 2 or m[STATUE]))) == {}


def test_a_happening_only_the_change_brings_everywhere_is_no_line_of_this_room(house):
    def raises(m):
        m[STATUE] |= bool(m[KEY] & 4 and m[LUCK] % 32 == 0)
    assert asked(house(also=raises)) == {}
    in_here = lambda m: m[ROOM] == 0 and raises(m)
    assert asked(house(also=in_here)) == {("bit", STATUE, 1, 1): ({f"{KEY}&4": 1}, ())}


def test_only_the_lent_bits_are_no_news_not_the_rest_of_their_byte(house):
    """What the statue leaves stands in the same byte as the boss who must be dead for it (N1, Dec 25)."""
    def raises(m):
        m[KEY] |= m[KEY] & 4 and m[LUCK] % 16 == 0
    here = lambda m: m[ROOM] == 0 and raises(m)
    assert asked(house(also=here)) == {("bit", KEY, 1, 1): ({f"{KEY}&4": 1}, ())}


def test_a_change_that_carries_her_off_by_itself_is_no_way(house):
    """Junk on the hoard list may hold her room's number: set, it "opens" every wall."""
    def moves(m):
        if m[KEY] & 4:
            m[ROOM] = BEHIND[1]
    assert asked(house(always=moves)) == {}


def test_where_the_game_ends_nothing_happened(house):
    def ends(m):
        if m[SHOTS] >= 5 and m[LUCK] % 16 == 0:
            m[STATUE], m[JUNK] = 1, 99
    assert asked(house(also=ends)) == {}


def test_a_bit_that_moves_by_itself_here_is_no_news(house):
    """Though it stood still in all saves, and comes sooner with the shots."""
    def ticks(m):
        m[JUNK] |= 1 if m[LUCK] % (2 if m[SHOTS] else 64) == 0 else 0
    assert asked(house(also=ticks)) == {}


@pytest.fixture
def alone(house):
    """One check of a change, in a house of these rules: whether it holds."""
    def held(change, what, until=10 ** 7, patience=60, far=True, **rules):
        run, room = house(**rules)
        room = room if far else room._replace(far=[])
        saves, far = wonder.sights(run, room.saves, HERE), wonder.sights(run, room.far, HERE)
        line, holds = wonder.alone(run, HERE, run.still, saves, far, change, what, np.random.default_rng(3), patience, until)
        assert 0 <= line.times <= line.tries
        return holds
    return held


def test_a_check_wants_the_change_to_do_better_than_nothing_and_than_far_away(alone):
    here, anywhere = ({"also": lambda m, there=there: m.__setitem__(STATUE, m[STATUE] | bool((m[ROOM] == 0 or there) and m[LUCK] % 16 == 0 and m[KEY] & 4))} for there in (False, True))
    by_itself = {"also": lambda m: m.__setitem__(STATUE, m[STATUE] | (m[ROOM] == 0 and m[LUCK] % 64 == 0))}
    risen = ("bit", STATUE, 1, 1)
    assert [alone({f"{KEY}&4": 1}, risen, **rules) for rules in (here, anywhere, by_itself)] == [True, False, False]


def test_setting_low_never_raises(alone):
    """The little game takes a health of 1 in a room without a boss for a boss, and marks him dead when he's hit (Dec 25)."""
    dies = lambda m: m.__setitem__(DEAD, m[DEAD] | 2 * (m[HEALTH] == 1 and m[LUCK] % 16 == 0))
    assert [alone({f"{HEALTH}": 1}, DIES, also=dies, far_foe=foe) for foe in (0, 60)] == [True, False]


def test_a_bit_with_no_room_far_off_to_compare_with_is_no_line_but_a_room_is(alone):
    """In a run's first minutes her own shot in flight became an item so (the little game, Dec 25)."""
    rises = lambda m: m.__setitem__(STATUE, m[STATUE] | bool(m[ROOM] == 0 and m[LUCK] % 16 == 0 and m[KEY] & 4))
    assert [alone({f"{KEY}&4": 1}, ("bit", STATUE, 1, 1), far=far, also=rises) for far in (True, False)] == [True, False]
    assert alone({f"{SHOTS}": 9}, THROUGH, far=False, opens=lambda m: m[SHOTS] >= 5)


def test_a_check_that_runs_out_says_nothing(alone):
    assert not alone({f"{SHOTS}": 9}, THROUGH, until=1, opens=lambda m: m[SHOTS] >= 5)
    assert not alone({f"{SHOTS}": 4}, THROUGH, opens=lambda m: m[SHOTS] >= 5)


def test_one_save_alone_never_passes_a_check(alone):
    """However often: what is odd may be the save."""
    def lucky(m):
        m[STATUE] |= bool(m[KEY] & 4 and m[JUNK] and m[ROOM] == 0)
    assert not alone({f"{KEY}&4": 1}, ("bit", STATUE, 1, 1), also=lucky, own=lambda k: {"JUNK": k == 0}, still=(STATUE,))


def test_chance_is_that_of_a_coin():
    assert [wonder.chance_of(*thrown) for thrown in ((0, 0), (3, 0), (2, 1), (7, 0))] == [1, 1 / 8, 1 / 2, 1 / 128]


def win(start, **needed):
    return wonder.Win(start, needed)


def test_what_is_needed_together_stays_together_and_two_ways_are_two():
    wins = [win(k, a=5, b=1) for k in range(4)] + [win(k, c=3) for k in range(4, 7)]
    assert list(wonder.suspects(wins)) == [{"a": 5, "b": 1}, {"c": 3}]


def test_a_suspect_is_tried_as_what_did_for_half():
    """5 missiles got 3 of 20,800 through a red door; with the energy to stand there, one in 180 (P1, Dec 24)."""
    wins = [win(k, a=least) if k > 2 else win(k, a=least, b=30) for k, least in enumerate((5, 7, 50, 60, 70))]
    assert list(wonder.suspects(wins)) == [{"a": 50, "b": 30}]


@pytest.mark.parametrize("winners, holds", [(6, False), (7, True)])
def test_a_check_that_cant_pass_is_not_begun(house, winners, holds):
    run, room = house(opens=lambda m: m[SHOTS] >= 5)
    wins = {THROUGH: [win(k % winners, **{f"{SHOTS}": 9}) for k in range(20)]}
    lines, _, frames = wonder.checked(run, 1, (room, run.still, wins, 100, 10 ** 7))
    assert (bool(lines), frames > 0) == (holds, holds)


# --- which room, and what it costs ---

ROOMS = [("room", 9 * k, 0) for k in range(4)]


@pytest.fixture
def turn(monkeypatch):
    """take_turn with tries_in given, a gathering and a check of a frame each: [(room, pieces asked)]."""
    def taken(tries_in, asked, played, left, live=ROOMS):
        pieces = []
        archive = SimpleNamespace(steps=SimpleNamespace(tries_in=tries_in), active=SimpleNamespace(view=lambda: np.ones(len(live), bool)), places=[("scroll", *room[1:], 0, 0) for room in live], state=lambda i: b"%d" % i, positions=live)
        monkeypatch.setattr(wonder, "known", lambda *_: "all there is")
        monkeypatch.setattr(wonder, "gathered", lambda run, job: pieces.append(job[0]) or ({}, np.zeros(1, np.uint8), 1, 1))
        monkeypatch.setattr(wonder, "checked", lambda run, seed, job: ((), 0, 0))
        rows = wonder.take_turn(archive, SETTINGS, asked, played, left, 1, map, lambda text: None)
        assert {room.name for room in pieces} == {name for name, *_ in rows} and all(frames == sum(room.name == name for room in pieces) for name, _, frames in rows)
        for room in pieces:
            assert len(room.saves) == 1 and all(wonder.near(room.name, at) is False for _, at in room.far) and len(room.far) == len(set(live)) - 1
        return [(ROOMS.index(name), frames) for name, _, frames in rows]
    return taken


P = wonder.PIECE


def test_the_room_that_cost_most_beyond_its_wondering_goes_first(turn):
    tries_in = dict(zip(ROOMS, (10, 40, 30, 20)))
    assert turn(tries_in, [], 100 * P, 2 * P) == [(1, 1), (2, 1)]
    assert turn(tries_in, [Wonder(0, ROOMS[1], (), 25 * P)], 100 * P, 2 * P) == [(2, 1), (3, 1)]


def test_an_asking_is_as_long_as_all_before_it(turn):
    assert turn(dict.fromkeys(ROOMS[:1], 1), [Wonder(0, ROOMS[0], (), 2 * P), Wonder(0, ROOMS[0], (), P)], 100 * P, 5 * P) == [(0, 3)]


def test_what_the_account_cant_pay_waits(turn):
    asked = [Wonder(0, ROOMS[0], (), 4 * P)]
    assert turn(dict(zip(ROOMS, (90, 5, 5, 0))), asked, 100 * P, 3.9 * P) == [(1, 1), (2, 1), (3, 1)]
    assert turn(dict.fromkeys(ROOMS, 1), [], 100 * P, .99 * P) == turn(dict.fromkeys(ROOMS, 1), [], 0, 0) == []


def test_a_room_nobody_lives_in_and_the_ending_are_not_asked(turn):
    assert turn({ROOMS[0]: 5, ROOMS[3]: 90, wonder.BEATEN: 99}, [], 100 * P, 9 * P, live=ROOMS[:3]) == [(0, 1)]


def test_what_a_line_says_already_is_not_asked_again():
    piece = ({DIES: [win(0, a=(0, 1, 1))], THROUGH: [win(0, a=(0, 1, 1))]}, np.array([3], np.uint8), 5, 7)
    _, still, wins, tries, frames = wonder.together(None, [piece, (piece[0], np.array([2], np.uint8), 5, 7)], {DIES})
    assert (still.tolist(), {what: len(some) for what, some in wins.items()}, tries, frames) == ([2], {THROUGH: 2}, 10, 14)


def test_what_the_run_knows_is_said_by_its_live_saves_alone(monkeypatch):
    memories = {"a": np.array([5, 0b0101, 30], np.uint8), "b": np.array([5, 0b0110, 20], np.uint8), "dead": np.array([0, 0, 99], np.uint8)}
    monkeypatch.setattr(workers, "emulator", lambda: SimpleNamespace(memory=memories.get))
    archive = SimpleNamespace(state=("dead", "a", "b").__getitem__, hoard_list="2,1&4,1&8", holdings=[(99, 4, 8), (30, 4, 0), (20, 4, 0)],
                              active=SimpleNamespace(view=lambda: np.array([False, True, True])), steps=SimpleNamespace(tries_in={HERE: 0}), anchors={})
    run = wonder.known(archive, SETTINGS)
    assert (run.still.tolist(), run.value.tolist(), run.most, run.stood_in) == ([255, 0b11111100, 255 ^ 30 ^ 20], [5, 0b0101, 30], {"2": 30, "1&4": 1}, {HERE})


# --- the tiny game ---

def test_only_a_health_falls_while_she_stays(tmp_path, monkeypatch):
    """As she leaves, the next room's number and walls fall too: set low, they opened ways to nowhere."""
    rom, at = build.built()
    (tmp_path / "tiny.nes").write_bytes(rom)
    emulator = Emulator(os.environ["QUICKNES_CORE"], str(tmp_path / "tiny.nes"))
    monkeypatch.setattr(workers, "emulator", lambda: emulator)
    emulator.load(emulator.power_on)
    fighting = []
    for line in LINE[:ENDING]:
        press(emulator, [line])
        state, memory = emulator.save(), emulator.memory()
        if memory[at["room"]] == 1 and memory[at["foe"]] == build.KNOBS["BOSS_HEALTH"]:
            fighting.append((state, (0, 0)))
    value = emulator.memory(fighting[0][0]).copy()
    run = wonder.Run(frozenset(), np.full(len(value), 255, np.uint8), value, {f"{at[name]}": 12 for name in ("ammo", "energy")}, Settings(), None)
    falls, still = wonder.only_falls(run, wonder.sights(run, fighting, HERE), np.random.default_rng(1))
    assert f"{at['foe']}" in falls and not {f"{at[name]}" for name in ("room", "ammo", "energy")} & {*falls}
    assert len(falls) < 40 and still[at["dead"]] == 255 != still[at["foe"]]
