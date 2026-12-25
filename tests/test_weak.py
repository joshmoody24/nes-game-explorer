"""weak.py on the tiny game: the first boss's health is named with nothing told, from saves too poor to hit him."""
import os

import numpy as np

import weak
import workers
from emulator import Emulator
from tests.test_tiny import LINE, ENDING, press
from tiny import build


def test_a_boss_out_of_reach_is_named_by_what_his_death_leaves(tmp_path, monkeypatch):
    rom, at = build.built()
    (tmp_path / "tiny.nes").write_bytes(rom)
    emulator = Emulator(os.environ["QUICKNES_CORE"], str(tmp_path / "tiny.nes"))
    monkeypatch.setattr(workers, "emulator", lambda: emulator)
    emulator.load(emulator.power_on)
    fighting = []
    for line in LINE[:ENDING]:
        press(emulator, [line])
        memory = emulator.memory()
        if memory[at["room"]] == 1 and memory[at["foe"]] == build.KNOBS["BOSS_HEALTH"]:
            fighting.append(weak.poked(emulator.save(), {at["ammo"]: 0}))
    memory = emulator.memory(fighting[0]).copy()
    known = weak.Known(np.full(len(memory), 255, np.uint8), memory, {at["ammo"]: 12})
    found, _, _ = weak.weaknesses(known, 1, (("room", 1, 0), fighting))
    assert at["foe"] in {one.byte for one in found}
    assert all((at["dead"], 1, 1) in {mark for mark, _ in one.marks} for one in found if one.byte == at["foe"])
