"""core/src/dreams.rs names the little game's boss from saves of his room, nothing told. (What it makes of names is tested there.)"""
import json
import os
import subprocess

import numpy as np
import pytest

import go_explore
import tries
from controls import FRAMES_PER_STEP, actions
from dice import Dice
from emulator import Emulator
from supplies import even_odds
from tests.test_tiny import ENDING, LINE, press
from tiny import build

HERE = (1, 0)
A_PIECE = 512_000


@pytest.fixture(scope="module")
def little(tmp_path_factory):
    """ask(killers): the Dreams of sixteen askings of the first boss's room, that many saves of who killed him among the ten or so of who has no shots left; and where the game keeps things."""
    folder = tmp_path_factory.mktemp("little")
    rom, at = build.built()
    (folder / "tiny.nes").write_bytes(rom)
    emulator = Emulator(os.environ["QUICKNES_CORE"], str(folder / "tiny.nes"))
    emulator.load(emulator.power_on)
    fighting, lived, dice = [], [], Dice(1)
    for line in LINE[:ENDING]:
        press(emulator, [line])
        state, memory = emulator.save(), emulator.memory().copy()
        if memory[at["dead"]]:
            break
        lived.append(memory)
        if memory[at["room"]] == 1 and memory[at["foe"]] == build.KNOBS["BOSS_HEALTH"]:
            fighting.append(poked(emulator, state, {at["ammo"]: 0}))
        for _ in range(3):
            for button in even_odds(dice, 200):
                emulator.run(actions(True)[button], FRAMES_PER_STEP)
            if not emulator.memory()[at["dead"]]:
                lived.append(emulator.memory().copy())
        emulator.load(state)
    rules = tries.rules(go_explore.parse_arguments(["test"])[1])

    def ask(killers):
        killed = [poked(emulator, fighting[k % len(fighting)], {at["dead"]: 1, at["foe"]: 0}) for k in range(killers)]
        memories = np.stack(lived + [emulator.memory(state) for state in killed])
        told = {"rules": rules, "known": {"first": memories[0].tolist(), "differed": np.bitwise_or.reduce(memories ^ memories[0]).tolist()}, "lasting": [at["dead"]],
                "most": [(at["ammo"], 12)], "state_size": len(fighting[0]), "rooms": [(HERE, len(fighting) + killers)]}
        (folder / "rooms").write_bytes(json.dumps(told, default=int).encode() + b"\n" + b"".join(killed + fighting))
        done = subprocess.run([os.environ["EXPLORER"], "dream", "--rom", folder / "tiny.nes", "--threads", "4", "--times", "16", folder / "rooms"], capture_output=True, text=True, check=True)
        *dreams, bosses = map(json.loads, done.stdout.splitlines())
        return dreams, bosses
    return ask, at


def poked(emulator, state, values):
    copy = bytearray(state)
    for offset, value in zip(emulator.state_offsets(list(values)).tolist(), values.values()):
        copy[offset] = value
    return bytes(copy)


@pytest.mark.slow
@pytest.mark.parametrize("killers, least", [(0, 12), (1, 5), (300, 5)], ids=["nobody killed him", "somebody did", "his killers crowd the room"])
def test_a_boss_out_of_reach_is_named_and_none_of_the_other_bytes_that_fall(little, killers, least):
    ask, at = little
    dreams, bosses = ask(killers)
    named = [found for dream in dreams for found in dream["found"]]
    print([(found["byte"], found["wins"], found["tries"], found["marks"]) for found in named], [dream["frames"] for dream in dreams])
    assert {found["byte"] for found in named} == {at["foe"]}
    assert len(named) >= least  # beside killers half the draws are theirs, and he is named in about every second asking
    assert [at["dead"], 1, 1] in named[0]["marks"]
    assert [(boss["room"], boss["health"]) for boss in bosses] == [(list(HERE), at["foe"])]
    assert all(dream["frames"] <= A_PIECE for dream in dreams)
