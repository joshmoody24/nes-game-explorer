"""Learning how to spend a supply, in a made-up console: SELECT switches the gun on and off, B fires it when on, and each shot costs one and takes 3 of what
stands in every fourth room."""
import types

import numpy as np
import pytest

import learned_skills
import skills
import workers
from emulator import BUTTONS

AMMO, GUN, HELD, ROOM, AWAY, HEALTH, SIZE = 40, 41, 42, 43, 44, 45, 0x2800  # HELD: the buttons of the step before; AWAY: see Hurts
MODE, GAME_OVER = 0x1E, 4
PRESSED = lambda mask, name: mask >> BUTTONS[name] & 1


class Console:
    """works: whether a shot costs ammo in a room. kills: it ends the game too. leaks: a round is lost at every step anyway."""

    def __init__(self, works=lambda room: True, kills=False, leaks=False):
        self.works, self.kills, self.leaks, self.ram = works, kills, leaks, bytearray(SIZE)

    def load(self, state):
        self.ram = bytearray(state)

    def save(self):
        return bytes(self.ram)

    def view(self, state):
        return state

    def memory(self, state):
        return np.frombuffer(state, np.uint8)

    def state_offsets(self, bytes_):
        return bytes_

    def run(self, mask, frames):
        ram, fresh = self.ram, mask & ~self.ram[HELD]
        ram[GUN] ^= PRESSED(fresh, "SELECT")
        if PRESSED(fresh, "B") and ram[GUN] and ram[AMMO] and self.works(ram[ROOM]):
            ram[AMMO] -= 1
            ram[HEALTH] = max(ram[HEALTH] - 3, 0)
            ram[MODE] = GAME_OVER if self.kills else ram[MODE]
        if self.leaks and ram[AMMO]:
            ram[AMMO] -= 1
        ram[HELD] = mask & 255


class Hurts(Console):
    """No button is special: something waits a few steps away and costs one, once, as she moves."""

    def run(self, mask, frames):
        if mask and self.ram[AWAY]:
            self.ram[AWAY] -= 1
            self.ram[AMMO] -= self.ram[AWAY] == 0


def archive(rooms=24, saves=20, ammo=9, away=range(1, 2)):
    """saves live saves in each room; everything the console doesn't use is noise. away: one of these, for Hurts."""
    rng, states = np.random.default_rng(0), []
    for k in range(rooms * saves):
        ram = rng.integers(256, size=SIZE, dtype=np.uint8)
        ram[MODE], ram[AMMO], ram[GUN], ram[HELD], ram[ROOM], ram[AWAY], ram[HEALTH] = 3, ammo, 0, 0, k // saves, rng.choice(away), 90 * (k // saves % 4 == 0)
        states.append(ram.tobytes())
    return types.SimpleNamespace(places=[(0, k // saves * 100, 0) for k in range(len(states))], active=np.ones(len(states), bool), ends_of_lines=list, state=states.__getitem__)


def learned(monkeypatch, console, saves):
    monkeypatch.setattr(workers, "emulator", lambda: console)
    monkeypatch.setattr(learned_skills, "room_of", lambda place: place[1])
    return learned_skills.learned(saves, AMMO, "", np.random.default_rng(0), lambda f, jobs: list(map(f, jobs)))


def test_it_learns_to_switch_the_gun_on_and_not_to_switch_it_off_again(monkeypatch):
    text, said = learned(monkeypatch, Console(), archive())
    pieces = skills.read(text)[0]
    memory = np.zeros(SIZE, np.uint8)
    pressed = {}
    for on in (0, 1):
        memory[GUN] = on
        console = Console()
        console.ram[GUN], console.ram[AMMO] = on, 9
        for press in next(steps for when, steps in pieces if when is None or memory[when[0]] == when[1]):
            console.run(press, 4)
        pressed[on] = console.ram[AMMO]
    assert pressed == {0: 8, 1: 8}, said


def test_a_rule_is_tried_whole_shorter_and_beside_the_one_known(monkeypatch):
    asked = {}
    B, SELECT, WALK = (1 << BUTTONS[name] for name in ("B", "SELECT", "LEFT"))
    monkeypatch.setattr(learned_skills, "when_to_press", lambda learn, check, lengths: [(7, 1, 0), (GUN, 1, 0), (None, None, 1)])
    monkeypatch.setattr(learned_skills, "cut", lambda byte, play: (WALK, B) if play[1][0] % 2 else (SELECT, B))
    monkeypatch.setattr(learned_skills.damage, "most_damage", lambda archive, rooms, byte, candidates, rng, map_: (asked.update(c=candidates), (None, ""))[1])
    monkeypatch.setattr(workers, "emulator", Console)
    monkeypatch.setattr(learned_skills, "room_of", lambda place: place[1])
    def candidates(known):
        learned_skills.learned(archive(), AMMO, known, np.random.default_rng(0), lambda f, jobs: list(map(f, jobs)))
        return asked["c"]
    rule = candidates("")
    first, last = (skills.written([(None, skills.read(rule[0])[0][k][1])]) for k in (0, 2))
    assert rule == [f"7=1?{first}:{GUN}=1?{first}:{last}", f"{GUN}=1?{first}:{last}", last, f"7=1?B:{GUN}=1?B:{last}", f"{GUN}=1?B:{last}"]
    assert candidates("DOWN") == [*rule, "DOWN"] and candidates(rule[1]) == rule


@pytest.mark.parametrize("works", [lambda room: room == 0, lambda room: room in (0, 1), lambda room: room % 5 == 0])
def test_a_piece_that_spends_it_in_few_of_the_rooms_isnt_taken(monkeypatch, works):
    text, said = learned(monkeypatch, Console(works), archive())
    assert (text, said[:7]) in ((None, "too few"), ("", "none of"))


def test_rooms_where_it_cant_be_spent_at_all_dont_speak_against_a_skill(monkeypatch):
    text, said = learned(monkeypatch, Console(lambda room: room % 4 == 0), archive(rooms=160, saves=10))
    assert text and " from 100% " in said


def test_where_nothing_can_be_damaged_a_skill_cant_be_told_from_waste(monkeypatch):
    harmless = archive()
    harmless.state = lambda i, state=harmless.state: state(i)[:HEALTH] + b"\0" + state(i)[HEALTH + 1:]
    text, said = learned(monkeypatch, Console(), harmless)
    assert text is None and "nothing it damages was found" in said


def test_too_few_saves_or_nobody_holding_any_is_said_as_such(monkeypatch):
    for few in (archive(rooms=2, saves=3), archive(ammo=0)):
        text, said = learned(monkeypatch, Console(), few)
        assert text is None and said.startswith("too few rooms to say")


def test_a_supply_no_button_spends_gets_no_skill(monkeypatch):
    text, said = learned(monkeypatch, Console(lambda room: False), archive())
    assert text == "" and said.startswith("none of")


def test_pieces_are_cut_learned_and_checked_in_rooms_of_their_own(monkeypatch):
    monkeypatch.setattr(workers, "emulator", Console)
    monkeypatch.setattr(learned_skills, "room_of", lambda place: place[1])
    saves = archive()
    rooms = learned_skills.saves_by_room(saves, np.random.default_rng(0))
    groups = [{state[ROOM] for _, state in group} for group in learned_skills.holders(saves, rooms, AMMO)]
    assert sorted(map(len, groups)) == [6, 6, 12] and len(set.union(*groups)) == 24


def test_what_ends_the_game_or_happens_anyway_is_no_skill(monkeypatch):
    for console in (Console(kills=True), Console(leaks=True)):
        text, said = learned(monkeypatch, console, archive())
        assert text == "" and said.startswith("none of")


@pytest.mark.parametrize("away", [range(1, 9), range(3, 7), range(4, 9), range(5, 8)])
def test_where_any_buttons_do_as_well_there_is_no_skill(monkeypatch, away):
    text, said = learned(monkeypatch, Hurts(), archive(away=away))
    assert not text


def test_a_save_that_loses_it_anyway_proves_nothing(monkeypatch):
    fires = [skills.read("SELECT,B")[0][-1][1]]
    for leaks in (False, True):
        monkeypatch.setattr(workers, "emulator", lambda: Console(leaks=leaks))
        assert (learned_skills.spent_by(AMMO, fires, archive().state(0)) is None) == leaks


def test_a_share_counts_rooms_not_saves():
    assert learned_skills.room_share(np.array([1, 1, 1, 1, 0]), np.array([3, 3, 3, 3, 7])) == 0.5


def tried(rng, rooms, rates, memory=lambda room: np.zeros(0, np.uint8), saves=8):
    """saves tries in each of rooms: rates(room), how often each of the pieces works there; memory(room), what the bytes read there."""
    room = np.repeat(rooms, saves)
    works = np.array([rng.random(len(rates(r))) < rates(r) for r in room])
    return learned_skills.Tried(room, np.array([memory(r) for r in room]), works)


def conditions(learn, check):
    return len(learned_skills.when_to_press(learn, check, np.ones(learn.works.shape[1]))) - 1


def test_a_byte_that_only_names_the_room_is_no_condition():
    """Each room has its own piece that works, and 2,000 bytes that read the same all over it."""
    found = 0
    for seed in range(40):
        rng = np.random.default_rng(seed)
        rates, bytes_ = rng.random((40, 5)) < 0.35, rng.integers(8, size=(40, 2000), dtype=np.uint8)
        learn, check = (tried(rng, rooms, rates.__getitem__, bytes_.__getitem__) for rooms in (range(20), range(20, 40)))
        found += conditions(learn, check) > 0
    assert found <= 6  # one try at 5% a seed


def test_many_saves_of_one_room_are_one_voice():
    """A second piece works better when a byte is 1, but only in one of the rooms it was checked in, which has 60 saves."""
    rng = np.random.default_rng(0)
    both = lambda rooms, better, saves: tried(rng, rooms, lambda room: [0.5, better(room)], lambda room: rng.integers(2, size=1, dtype=np.uint8), saves)
    learn = both(range(10), lambda room: 1.0, 20)
    crowd, others = both([10], lambda room: 1.0, 60), both(range(11, 20), lambda room: 0.5, 4)
    check = learned_skills.Tried(*(np.concatenate(columns) for columns in zip(crowd, others)))
    assert conditions(learn, check) == 0


def test_a_switch_is_found_among_ten_thousand_bytes_that_say_nothing():
    rng = np.random.default_rng(0)
    def tries(rooms):
        room, memory = np.repeat(rooms, 10), rng.integers(8, size=(10 * len(rooms), 10_000), dtype=np.uint8)
        works = np.stack([memory[:, GUN] == 1, rng.random(len(room)) < 0.5], 1)
        return learned_skills.Tried(room, memory, works)
    assert learned_skills.when_to_press(tries(range(20)), tries(range(20, 40)), np.ones(2)) == [(GUN, 1, 0), (None, None, 1)]


def relearned(monkeypatch, proven, asked, known, finds, junk=()):
    import contextlib
    import go_explore
    notes, learned_now = [], []
    monkeypatch.setattr(learned_skills, "learned", lambda archive, byte, known, rng, map_: learned_now.append(byte) or (finds[byte], "said"))
    run = types.SimpleNamespace(supply_verdicts=types.SimpleNamespace(proven=lambda: set(proven), junk=lambda: set(junk)))
    explorers = types.SimpleNamespace(spare=lambda: contextlib.nullcontext(types.SimpleNamespace(map=map)))
    now = go_explore.relearn_skills(run, explorers, asked, known, None, lambda *what: notes.append(what))
    return now, notes, learned_now


def test_a_supply_is_learned_when_it_is_asked_anew_or_new_and_forgotten_once_it_is_junk(monkeypatch):
    now, notes, learned_now = relearned(monkeypatch, proven=[1, 2, 3], asked=[2, 9], known={1: "A", 2: "B", 4: "DOWN"}, finds={2: "SELECT,B", 3: ""}, junk=[4])
    assert learned_now == [2, 3]  # 1 wasn't asked, 9 isn't proven
    assert now == {1: "A", 2: "SELECT,B", 3: ""} and sorted(notes) == [(2, "SELECT,B"), (3, ""), (4, None)]
    assert learned_skills.together(now) == "A;SELECT,B"


def test_a_supply_that_nothing_was_found_for_isnt_learned_again_before_it_is_asked_again(monkeypatch):
    assert relearned(monkeypatch, proven=[3], asked=[], known={3: ""}, finds={3: "B"}) == ({3: ""}, [], [])


def test_what_was_known_stands_where_the_learning_cant_say_and_it_is_learned_again_when_the_judge_asks(monkeypatch):
    """Not at every relearning: to look for what a supply damages takes up to a minute, and energy damages nothing."""
    known = {1: "A", 2: ""}
    assert relearned(monkeypatch, proven=[1, 2], asked=[1], known={1: "A"}, finds={1: None, 2: None}) == (known, [(2, "")], [1, 2])
    assert relearned(monkeypatch, proven=[1, 2], asked=[], known=known, finds={}) == (known, [], [])
    assert relearned(monkeypatch, proven=[1, 2], asked=[2], known=known, finds={2: "B"}) == ({1: "A", 2: "B"}, [(2, "B")], [2])


def test_a_run_resumed_or_forked_anywhere_has_the_same_skills_and_learns_at_the_same_times_as_one_that_ran_through(monkeypatch, tmp_path):
    import facts
    connection = facts.connect(tmp_path / "facts.sqlite")
    for seed in range(20):
        rng = np.random.default_rng(seed)
        through, run, broken = {}, facts.new_run(connection, "test"), {}
        for chunk in range(12):
            kind = {byte: rng.choice(["proven", "proven", "junk", "neither"]) for byte in range(4)}
            judged = {"proven": [b for b in kind if kind[b] == "proven"], "junk": [b for b in kind if kind[b] == "junk"], "asked": [b for b in kind if rng.random() < 0.3],
                      "finds": {b: rng.choice(["A", "B", "", None]) for b in kind}}
            through, _, learned_now = relearned(monkeypatch, known=through, **judged)
            broken, notes, learned_too = relearned(monkeypatch, known=broken, **judged)
            with connection:
                connection.executemany("INSERT INTO skills (run, chunk, byte, at_frames, text) VALUES (?, ?, ?, 0, ?)", [(run, chunk, *note) for note in notes])
            assert broken == through and learned_too == learned_now
            if (way := rng.choice(["on", "resumed", "forked"])) != "on":
                run = facts.new_run(connection, "fork", parent_run=run) if way == "forked" else run
                broken = facts.skills(connection, run)


def test_a_fork_whose_judge_hasnt_asked_yet_keeps_the_skills_it_inherits(monkeypatch):
    assert relearned(monkeypatch, proven=[], asked=[1], known={1: "A"}, finds={}) == ({1: "A"}, [], [])


def test_a_resume_and_a_fork_go_on_with_the_skills_the_run_had_last(tmp_path):
    import facts
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "test")
    with connection:
        connection.executemany("INSERT INTO skills (run, chunk, byte, at_frames, text) VALUES (?, ?, ?, ?, ?)", [(run, 0, 5, 10, "B"), (run, 0, 6, 10, "A"), (run, 1, 5, 20, ""), (run, 2, 6, 30, "DOWN")])
    fork = facts.new_run(connection, "a fork", parent_run=run)
    assert facts.skills(connection, run) == facts.skills(connection, fork) == {5: "", 6: "DOWN"}
    with connection:
        connection.execute("INSERT INTO skills (run, chunk, byte, at_frames, text) VALUES (?, 0, 5, 40, 'B')", (fork,))
    assert facts.skills(connection, fork) == {5: "B", 6: "DOWN"} and facts.skills(connection, run) == {5: "", 6: "DOWN"}
    with connection:
        connection.execute("INSERT INTO skills (run, chunk, byte, at_frames, text) VALUES (?, 1, 6, 50, NULL)", (fork,))
    assert facts.skills(connection, fork) == {5: "B"}
    assert facts.skills(connection, facts.new_run(connection, "another")) == {}
