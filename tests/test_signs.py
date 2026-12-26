"""A game's signs (signs.py) say what its own words for them say."""
import random

import numpy as np
import pytest

import signs
from metroid import memory as metroid
from metroid.cases import spot

STATUES = {"kraid killed": 0x687B - 0x6000 + 0x800, "ridley killed": 0x687C - 0x6000 + 0x800}


def random_memories(count=20_000):
    dice = random.Random(0)
    memory = np.zeros(0x2800, np.uint8)
    for _ in range(count):
        memory[0x1E] = dice.choice((3, 4, 9))
        memory[0x106], memory[0x107] = dice.choice((0, 1, dice.randrange(256))), dice.choice((0, 0x7F, 0x80, 0x8F, 0x90, dice.randrange(256)))
        for byte in STATUES.values():
            memory[byte] = dice.choice((0, 0x7C, 1, 2, 0x80, dice.randrange(256)))
        yield memory


def test_metroids_signs_are_its_words():
    profile = __import__("metroid").PROFILE
    seen = set()
    for memory in random_memories():
        alive = memory[metroid.GAME_MODE] != metroid.PLAYING or spot(memory) is not None
        dead = {name: bool(memory[byte] & 0x83) for name, byte in STATUES.items()}
        assert profile.alive(memory) == alive and profile.game_over(memory) == (memory[metroid.GAME_MODE] == 4)
        assert {name: sign(memory) for name, sign in profile.milestones.items()} == dead
        seen |= {(alive, *dead.values())}
    assert len(seen) == 8


def test_a_table_holds_the_whole_sign():
    sign = signs.AnyOf((signs.Not(signs.Byte(3, 1, 4)), signs.AllOf((signs.Byte(7, 2),))))
    assert signs.table(sign) == {"any": [{"not": {"byte": [3, 1, 4]}}, {"all": [{"byte": [7, 2, 255]}]}]}
    assert signs.table(signs.NEVER) == {"any": []} and not signs.NEVER({})


def test_what_is_no_sign_is_refused():
    with pytest.raises(TypeError, match="not a sign"):
        signs.table(lambda memory: True)
