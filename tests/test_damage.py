"""Which skill does most damage, in the made-up console of test_learned_skills: what stands in a room loses 3 a shot, once the gun is on."""
import numpy as np

import damage
import workers
from emulator import button_mask
from test_learned_skills import AMMO, GUN, HEALTH, HELD, PRESSED, ROOM, Console, archive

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


def test_a_skill_that_does_no_more_than_ordinary_presses_isnt_taken(monkeypatch):
    class Sprays(Range):
        """Any button pressed anew fires."""
        def run(self, mask, frames):
            self.ram[GUN] = 1
            super().run(BUTTON_B if mask & 255 & ~self.ram[HELD] else 0, frames)
            self.ram[HELD] = mask & 255
    text, said = most_damage(monkeypatch, ["B"], archive(), Sprays)
    assert text == damage.NO_SKILL, said


def test_her_own_position_is_no_health(monkeypatch):
    """It falls evenly when a skill that walks into something is pressed again and again (byte 80 for energy at OR3, Dec 23)."""
    class Walks(Console):
        def run(self, mask, frames):
            left, right = PRESSED(mask & ~self.ram[HELD], "LEFT"), PRESSED(mask & ~self.ram[HELD], "RIGHT")
            self.ram[WANDERS] = (self.ram[WANDERS] + right - left) % 256
            self.ram[AMMO] -= left and self.ram[AMMO] > 0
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
    text, said = most_damage(monkeypatch, [FIRES], archive(rooms=1, saves=8))
    assert text is None and "too few to say" in said


def shots(hits, otherwise, line=False):
    """What healths is told of one room, and each save's parent: saves on one line if line."""
    seen = [("room", i, ({HEALTH: 3}, [])) for i in range(hits)] + [("room", hits + i, ({}, [HEALTH])) for i in range(otherwise)]
    return damage.healths(seen, [i - 1 if line else -1 for i in range(hits + otherwise)])


def test_health_loses_the_same_from_more_saves_than_luck_and_a_line_is_one_witness():
    assert shots(5, 0) == {HEALTH: {3}} and shots(4, 0) == {} and shots(5, 3) == {} and shots(20, 0, line=True) == {}


def test_two_weapons_that_take_different_amounts_show_the_same_health():
    seen = [("room", i, ({HEALTH: 1 + 3 * (i % 2)}, [])) for i in range(6)]
    assert damage.healths(seen, [-1] * 6) == {HEALTH: {1, 4}}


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
    most = max(damage.damage(damage.skills.read(f"{AMMO} by wait,B"), (bytes(state), {HEALTH: {3}}, seed)) for seed in range(20))
    assert most == (6 / 3) ** 2


def test_the_state_whose_supply_was_taken_by_hand_stays_inside(monkeypatch):
    """It never was played to: kept, it would be a save nobody can reach."""
    saves = archive(rooms=8)
    before = [saves.state(i) for i in range(len(saves.places))]
    monkeypatch.setattr(workers, "emulator", Range)
    hits, changed = damage.shot(AMMO, AMMO, ([steps for _, steps in damage.skills.read(f"{AMMO} by {FIRES}")[0].pieces], before[0]))
    assert {type(byte) for byte in (*hits, *hits.values(), *changed)} <= {int}
    most_damage(monkeypatch, [FIRES], saves)
    assert before == [saves.state(i) for i in range(len(saves.places))]
