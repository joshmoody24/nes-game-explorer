"""weak.py on the tiny game: the first boss's health is named with nothing told, from saves too poor to hit him."""
import os

import numpy as np

import dreams
import weak
import workers
from emulator import Emulator
from supplies import even_odds
from tests.test_tiny import LINE, ENDING, press
from tiny import build


def test_a_boss_out_of_reach_is_named_by_what_his_death_leaves(tmp_path, monkeypatch):
    rom, at = build.built()
    (tmp_path / "tiny.nes").write_bytes(rom)
    emulator = Emulator(os.environ["QUICKNES_CORE"], str(tmp_path / "tiny.nes"))
    monkeypatch.setattr(workers, "emulator", lambda: emulator)
    emulator.load(emulator.power_on)
    fighting, lived, luck = [], [], np.random.default_rng(1)  # lived: what the run's saves held, no boss dead in any
    for line in LINE[:ENDING]:
        press(emulator, [line])
        state, memory = emulator.save(), emulator.memory().copy()
        if memory[at["dead"]]:
            break
        lived.append(memory)
        if memory[at["room"]] == 1 and memory[at["foe"]] == build.KNOBS["BOSS_HEALTH"]:
            fighting.append(weak.poked(state, {at["ammo"]: 0}))
        for _ in range(3):
            weak.press(even_odds(luck, dreams.STEPS))
            lived.append(emulator.memory().copy())
        emulator.load(state)
    lived = np.stack([memory for memory in lived if not memory[at["dead"]]])
    known = weak.Known(~np.bitwise_or.reduce(lived ^ lived[0]), lived[0], {at["ammo"]: 12})
    found, asked, _ = weak.weaknesses(known, 1, (("room", 1, 0), fighting))
    assert asked < 20  # not the room's walls and number, which fall as she leaves
    assert at["foe"] in {one.byte for one in found}
    assert all((at["dead"], 1, 1) in {mark for mark, _ in one.marks} for one in found if one.byte == at["foe"])
