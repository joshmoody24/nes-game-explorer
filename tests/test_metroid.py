import ast
import json
import os
import subprocess

import numpy as np
import pytest

from dice import Dice
import facts
import game
import replay
import starts
import states
from controls import FRAMES_PER_STEP, actions
from emulator import Emulator
from explorers import ROM, Settings, explore, place_of_state
from game_position import Axis, Model
from listening import Experience
from metroid.grading import progress
from metroid.memory import KRAID_STATUE, RIDLEY_STATUE, at, kraid_dead, ridley_dead
from shared_places import Known

SAMUS_X, NEVER_CHANGES = 0x30E, 0x7F0


def memory_with(**statues):
    memory = np.zeros(at(0x8000), dtype=np.uint8)
    for address, value in statues.items():
        memory[at({"kraid": KRAID_STATUE, "ridley": RIDLEY_STATUE}[address])] = value
    return memory


# 1: just killed. 130: his statue was shot up. 128: the same save line after a death and restart (the after-Kraid
# run, Dec 9: 43,506 saves held 128 and the old "& 3" read them as Kraid alive).
@pytest.mark.parametrize("value", [1, 130, 128])
def test_a_boss_stays_dead_once_his_statue_is_raised(value):
    assert kraid_dead(memory_with(kraid=value)) and not ridley_dead(memory_with(kraid=value))
    assert ridley_dead(memory_with(ridley=value)) and not kraid_dead(memory_with(ridley=value))
    assert progress(memory_with(kraid=value, ridley=value))["bosses"] == 2


def test_no_boss_is_dead_at_the_start():
    assert not kraid_dead(memory_with()) and not ridley_dead(memory_with())


@pytest.mark.parametrize("layer", [(), (SAMUS_X,)])
def test_a_try_keeps_nothing_from_a_change_of_the_layer_until_the_player_moves(layer):
    """Zelda's song, which tells its caves apart, stops at a death: 38% of a run's live saves were dying ones. Here the player's byte stands still for good."""
    model, emulator = Model((Axis(0x50, 1, 0xFD), Axis(0x4F, 1, 0xFC)), layer), Emulator(os.environ["QUICKNES_CORE"], ROM)
    settings, state = Settings(game_position=model.text(), player_bytes=str(NEVER_CHANGES)), game.current().start_game(emulator)
    before, late = emulator.memory(state)[SAMUS_X], []
    for seed in range(8):
        segment = explore(emulator, Dice(seed), settings, Known(), Experience(), 0, state, 0, place_of_state(emulator, state, settings), emulator.scroll(state))
        emulator.load(state)
        for steps, button in enumerate(segment.actions, 1):
            emulator.run(actions(True)[button], FRAMES_PER_STEP)
            if emulator.memory(emulator.save())[SAMUS_X] != before:
                late += [length for finds in segment.candidates.values() for _, length, *_ in finds if length >= steps]
                break
    assert bool(late) == (not layer)


@pytest.mark.slow
def test_a_run_by_the_games_own_position_replays_and_leads_back_to_power_on(tmp_path):
    """Two chunks by Metroid's bytes, then a run from their live saves: each save of either stands where its own bytes say, a replay gives the
    archive again, and the buttons of a save found in the second run lead there from power-on, through the first."""
    file = tmp_path / "facts.sqlite"
    model = Model((Axis(0x50, 1, 0xFD, 0x49, ((0, 1), (1, 1), (3, 1))), Axis(0x4F, 1, 0xFC, 0x49, ((1, 1), (2, 1), (3, 1)))))
    def play(*flags):
        return subprocess.run(["python", "-u", "go_explore.py", "test-position", "--minutes", "3", "--segments", "150", "--workers", "2", "--facts", str(file), *flags],
                              check=True, capture_output=True, text=True).stderr
    play("--game-position", model.text())
    play("--game-position", model.text(), "--resume", "1", "--chunk", "1", "--seed", "1")
    connection, emulator = facts.connect(file), Emulator(os.environ["QUICKNES_CORE"], ROM)
    (tmp_path / "rows").write_text("\n".join(str(row) for row, in connection.execute("SELECT row FROM states WHERE run = 1")) + "\n1000000")
    said = play("--start-saves", "1", "--start-rows", str(tmp_path / "rows"), "--seed", "2")
    assert "1 no longer live there" in said
    fork = facts.new_run(connection, "a fork by dead reckoning", parent_run=1, start_kind="run")
    with pytest.raises(subprocess.CalledProcessError) as refused:  # a fork may have another policy, but not other places
        play("--resume", "1", "--run-id", str(fork), "--fork", "--game-position", "")
    assert "run 1's places go by --game-position" in refused.value.stderr
    states.use(connection)
    assert "otherwise than that run: nothing" in said and json.loads(facts.run_row(connection, 2)["policy"])["game_position"] == model.text()
    for run in (1, 2):
        archive = replay.replayed(connection, run)
        live = np.flatnonzero(archive.active.view()).tolist()
        assert all(archive.positions[i] == model.position(emulator.memory(archive.state(i)), emulator.scroll(archive.state(i)))[0] for i in live)
    start = game.current().start_game(emulator)
    assert facts.rows_at(connection, 1, "saves", ("x", "y"), [0])[0] == model.position(emulator.memory(start), emulator.scroll(start))[0]
    stood = [(ast.literal_eval(place)[3:5], (x // 16, y // 16)) for run in (1, 2) for _, held in facts.columns(connection, run, "saves", ("place", "player_x", "player_y"))
             for place, x, y in zip(*held) if x is not None]
    assert stood and all(cell == player for cell, player in stood)
    came_from = [came_from for _, (held,) in facts.columns(connection, 2, "saves", ("came_from",)) for came_from in held if came_from is not None]
    assert set(came_from) <= {row for row, in connection.execute("SELECT row FROM states WHERE run = 1")} and len(set(came_from)) == len(came_from)
    found = max(i for i in live if archive.parents[i] >= 0)
    emulator.load(start)
    for button in facts.buttons(connection, 2, archive.rows[found]):
        emulator.run(actions(True)[button], FRAMES_PER_STEP)
    assert np.array_equal(emulator.memory(emulator.save()), emulator.memory(archive.state(found)))
    starts.extract(file, 2, facts.frames_so_far(connection, 2), tmp_path / "start.sqlite", processes=2)  # plays each save again from the first run's, and checks it
    states.use(None)
