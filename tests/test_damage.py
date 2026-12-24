"""Which skill does most damage, in the made-up console of test_learned_skills: what stands in a room loses 3 a shot, once the gun is on."""
import numpy as np
import pytest

import damage
import skills
import workers
from emulator import button_mask
from nes import SPRITE_PAGE
from test_learned_skills import AMMO, AWAY, GUN, HEALTH, HELD, PRESSED, ROOM, Console, archive

FIRES, MISSES = f"{GUN}=1?B:SELECT,B", f"{GUN}=1?B+UP:SELECT,B+UP"
BUTTON_B = button_mask("B")
COPY, CLOCK, WANDERS = 46, 47, 48


class Range(Console):
    """A shot upwards costs a round and hits nothing."""

    def run(self, mask, frames):
        health = self.ram[HEALTH]
        super().run(mask, frames)
        if PRESSED(mask, "UP"):
            self.ram[HEALTH] = health
        self.ram[COPY] = self.ram[AMMO]
        self.ram[CLOCK] = (self.ram[CLOCK] - 1) % 256
        self.ram[WANDERS] = (self.ram[WANDERS] + 7 * bool(mask)) % 256


def most_damage(monkeypatch, candidates, saves, console=Range):
    monkeypatch.setattr(workers, "emulator", console)
    rooms = {}
    for i in range(len(saves.places)):
        rooms.setdefault(saves.state(i)[ROOM], []).append(i)
    return damage.most_damage(saves, list(rooms.values()), AMMO, candidates, np.random.default_rng(0), lambda f, jobs: list(map(f, jobs)))


def test_the_skill_that_hits_is_taken_though_another_spends_as_much(monkeypatch):
    for candidates in ([FIRES, MISSES], [MISSES, FIRES]):
        text, said = most_damage(monkeypatch, candidates, archive())
        assert text == FIRES and f"(bytes {HEALTH})" in said and "in 6 rooms" in said  # neither what shows the rounds left, nor what falls by itself, nor what wanders


class Sprays(Range):
    """Any button pressed anew fires."""

    def run(self, mask, frames):
        self.ram[GUN] = 1
        super().run(BUTTON_B if mask & 255 & ~self.ram[HELD] else 0, frames)
        self.ram[HELD] = mask & 255


def test_what_falls_in_presses_that_spend_nothing_is_no_health(monkeypatch):
    """Where she stands falls evenly when a skill that walks into something is pressed again and again (byte 80 for energy at OR3, Dec 23)."""
    class Walks(Console):
        """In every other room something that hurts stands in her way as she walks left."""
        def run(self, mask, frames):
            left, right = PRESSED(mask & ~self.ram[HELD], "LEFT"), PRESSED(mask & ~self.ram[HELD], "RIGHT")
            self.ram[WANDERS] = (self.ram[WANDERS] + right - left) % 256
            self.ram[AMMO] -= left and self.ram[AMMO] > 0 and self.ram[ROOM] % 2
            self.ram[HELD] = mask & 255
    text, said = most_damage(monkeypatch, ["wait,LEFT"], archive(), Walks)
    assert text is None and "nothing it damages was found" in said


def test_where_nothing_has_health_nothing_can_be_said(monkeypatch):
    class Waste(Range):
        def run(self, mask, frames):
            super().run(mask, frames)
            self.ram[HEALTH] = 90
    text, said = most_damage(monkeypatch, [FIRES], archive(), Waste)
    assert text is None and "nothing it damages was found" in said


def test_a_lead_from_too_few_saves_says_nothing(monkeypatch):
    monkeypatch.setattr(damage, "with_health", lambda *_: {0: {HEALTH: {3}}})
    text, said = most_damage(monkeypatch, [FIRES], archive(rooms=1, saves=4))
    assert text is None and "from 4 saves, less from 0" in said


HIT, CHANGED, FELL, FELL_LESS, NOTHING = ([(HEALTH, 3)], [], []), ([], [HEALTH], []), ([], [], [(HEALTH, 3)]), ([], [], [(HEALTH, 1)]), ([], [], [])


@pytest.mark.parametrize("here, elsewhere, health", [
    ([HIT] * 5, [], True), ([HIT] * 4, [], False), ([HIT] * 5 + [CHANGED] * 3, [], False), ([HIT] * 5 + [NOTHING] * 50, [], True),
    ([HIT] * 8 + [CHANGED] * 4, [], False), ([HIT] * 5, [FELL] * 3, False), ([HIT] * 5, [FELL_LESS] * 90, True), ([HIT] * 5, [CHANGED] * 90, True)])
def test_health_loses_the_same_from_more_saves_than_speak_against_it(here, elsewhere, health):
    """What falls less without a shot was hit by a beam (Kraid's and Ridley's: 1, a missile 4). What changes in another room may be another thing."""
    seen = [(("here", i), said) for i, said in enumerate(here)] + [(("elsewhere", i), said) for i, said in enumerate(elsewhere)]
    assert damage.healths(seen) == ({"here": {HEALTH: {3}}} if health else {})


@pytest.mark.parametrize("one_save, health", [([HIT] * 9, False), ([HIT, HIT, FELL], True), ([HIT, FELL, FELL], False), ([HIT, HIT, CHANGED], True), ([HIT, CHANGED], False)])
def test_a_save_speaks_once_however_often_it_was_shot_from(one_save, health):
    """A shot still in the air as the walk ends may hit in presses that spend nothing."""
    saves = 1 if len(one_save) == 9 else 5
    assert bool(damage.healths([(("here", i), said) for i in range(saves) for said in one_save])) == health


def test_one_line_of_play_is_one_witness(monkeypatch):
    saves = archive()
    saves.ends_of_lines = lambda armed: [i for i in armed if i % 20 == 19]
    text, said = most_damage(monkeypatch, [FIRES], saves)
    assert text is None and "nothing it damages was found" in said


def test_a_lead_on_the_saves_it_was_chosen_on_isnt_enough(monkeypatch):
    """What it hits stands only in the first, third, ... save: on the others both miss, and the first is taken for the best. Nor does that say none is any good."""
    saves = archive(rooms=1, saves=60)
    healthy = saves.state
    saves.state = lambda i: healthy(i) if i % 2 == 0 else healthy(i)[:HEALTH] + b"\0" + healthy(i)[HEALTH + 1:]
    text, said = most_damage(monkeypatch, [MISSES, FIRES], saves)
    assert text is None and "less from 0 " not in said


def test_a_skill_that_does_less_than_ordinary_presses_is_refused(monkeypatch):
    """Not "can't say": a skill known before goes."""
    text, said = most_damage(monkeypatch, ["B"], archive(), Sprays)
    assert text == damage.NO_SKILL, said


@pytest.mark.parametrize("left, a_hit", [(2, 3), (90, 2)])
def test_a_change_that_is_no_hit_does_no_damage(monkeypatch, left, a_hit):
    """The byte was nearly 0 before anything hit it, or it falls by what no hit takes."""
    monkeypatch.setattr(workers, "emulator", Range)
    state = bytearray(archive().state(0))
    state[GUN], state[HEALTH] = 1, left
    assert not any(damage.damage("wait,B", (bytes(state), {HEALTH: {a_hit}}, seed)) for seed in range(20))


def test_a_line_ends_in_its_last_save_that_can_fire(monkeypatch):
    saves, asked = archive(ammo=2), []
    saves.ends_of_lines = lambda armed: asked.append(armed) or armed
    assert most_damage(monkeypatch, [FIRES], saves) == (None, "nothing it damages was found") and asked == [[]]


def test_rooms_where_something_was_hit_are_shot_in_again(monkeypatch):
    """Once round every save of 24 rooms doesn't hit often enough in one."""
    monkeypatch.setattr(damage, "SHOT_FROM", 72)
    text, said = most_damage(monkeypatch, [FIRES], archive())
    assert text == FIRES, said


def test_where_one_piece_misses_the_others_are_shot_too(monkeypatch):
    text, said = most_damage(monkeypatch, [MISSES, FIRES], archive(rooms=1, saves=12))
    assert text == FIRES, said


def test_two_weapons_that_take_different_amounts_show_the_same_health():
    assert damage.healths([(("here", i), ([(HEALTH, 1 + 3 * (i % 2))], [], [])) for i in range(10)]) == {"here": {HEALTH: {1, 4}}}


def test_the_last_hit_counts_whatever_the_byte_is_used_for_next(monkeypatch):
    """A red door's goes 5, 4, 3, 2, 1, 80."""
    class Door(Range):
        def run(self, mask, frames):
            health = self.ram[HEALTH]
            super().run(mask, frames)
            self.ram[HEALTH] = 200 if health == 3 and self.ram[HEALTH] == 0 else self.ram[HEALTH] if health != 200 else 197
    monkeypatch.setattr(workers, "emulator", Door)
    state = bytearray(archive().state(0))
    state[GUN], state[HEALTH] = 1, 6
    most = max(damage.damage("wait,B", (bytes(state), {HEALTH: {3}}, seed)) for seed in range(20))
    assert most == (6 / 3) ** 2


def shot(monkeypatch, console, skill=FIRES, ram=()):
    """What one save of a room where something has health says of the skill's pieces."""
    monkeypatch.setattr(workers, "emulator", console)
    state = bytearray(archive().state(0))
    for byte, value in dict(ram).items():
        state[byte] = value
    return damage.shot(AMMO, AMMO, [steps for _, steps in skills.read(skill)[0]], bytes(state))


@pytest.mark.parametrize("missed, health", [([0], [(HEALTH, 3)]), ([1], [(HEALTH, 3)]), ([0, 2], [])])
def test_one_shot_of_three_may_miss(monkeypatch, missed, health):
    class Misses(Range):
        def run(self, mask, frames):
            before = bytes(self.ram)
            super().run(mask, frames)
            if self.ram[AMMO] < before[AMMO] and 9 - before[AMMO] in missed:
                self.ram[HEALTH] = before[HEALTH]
    assert shot(monkeypatch, Misses)[0] == health


def test_a_shot_that_ends_the_game_is_none(monkeypatch):
    assert shot(monkeypatch, lambda: Range(kills=True))[0] == []


def test_the_moments_without_the_shot_have_its_other_buttons(monkeypatch):
    """She walks left as she fires: where she stands falls evenly, but not because of the shot."""
    class Walks(Range):
        def run(self, mask, frames):
            super().run(mask, frames)
            self.ram[AWAY] -= PRESSED(mask, "LEFT")
    assert shot(monkeypatch, Walks, "LEFT,B", {GUN: 1, AWAY: 200})[0] == [(HEALTH, 3)]


@pytest.mark.parametrize("byte, by_itself", [(AWAY, 1), (int(SPRITE_PAGE[0]), 0)])
def test_what_moves_by_itself_and_the_picture_are_no_health(monkeypatch, byte, by_itself):
    class Moves(Range):
        def run(self, mask, frames):
            before = self.ram[AMMO]
            super().run(mask, frames)
            self.ram[byte] = (self.ram[byte] + by_itself - 5 * (self.ram[AMMO] < before)) % 256
    assert shot(monkeypatch, Moves, ram={byte: 100})[0] == [(HEALTH, 3)]


def test_the_state_whose_supply_was_taken_by_hand_stays_inside(monkeypatch):
    """It never was played to: kept, it would be a save nobody can reach."""
    saves = archive(rooms=8)
    before = [saves.state(i) for i in range(len(saves.places))]
    monkeypatch.setattr(workers, "emulator", Range)
    most_damage(monkeypatch, [FIRES], saves)
    assert before == [saves.state(i) for i in range(len(saves.places))]
