"""A milestone (GameProfile.milestones, e.g. Kraid's death) counts only when a try turns it true and it stays true to
the try's end; go_explore saves the state and a screenshot of its first frame. A bench once read Kraid's hit points
dropping 94 to 0 in one try as a kill (Dec 19-20)."""
import dataclasses
import json
import os

import numpy as np

import explorers
import go_explore
from emulator import Emulator
from explorers import ROM, Settings, explore, place_of_state
from metroid.grading import MILESTONES
from metroid.memory import kraid_dead
from shared_places import Known

STATE = "cache/col11-bottom.state"


def true_on(steps):
    """A milestone test true on the given steps of the try (call 0 reads the start state, call k + 1 step k)."""
    calls = iter(range(10 ** 6))
    return lambda memory: next(calls) - 1 in steps


def tried(monkeypatch, milestones):
    monkeypatch.setattr(explorers, "GAME", dataclasses.replace(explorers.GAME, milestones=milestones))
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    state = open(STATE, "rb").read()
    settings = Settings()
    return emulator, explore(emulator, np.random.default_rng(0), settings, Known(), 0, state, 0,
                             place_of_state(emulator, state, settings), emulator.scroll(state))


def test_a_milestone_counts_only_if_it_holds_to_the_tries_end(monkeypatch):
    end = Settings().steps_per_segment * explorers.GAME.long_try_factor
    _, segment = tried(monkeypatch, {"steady": true_on(range(40, end)), "blip": true_on({10, 11, 12, 30}),
                                     "already": true_on(range(-1, end))})
    length = len(segment.actions)
    assert set(segment.milestones) == {"steady"} and segment.milestones["steady"][0] == 40
    assert segment.milestones["steady"][2] == length - 40
    assert segment.blips == {"blip": 3}  # its longest run; still true at the end it would have counted


def test_a_proved_milestone_is_saved_with_a_screenshot_of_its_first_frame(monkeypatch, tmp_path, capsys):
    emulator, segment = tried(monkeypatch, {"kraid killed": true_on(range(5, 10 ** 6)), "blip": true_on({3})})
    noted = go_explore.noted_milestones(tmp_path, emulator, segment, 1234)
    assert json.loads(json.dumps(noted)) == {"milestones": {"kraid killed": segment.milestones["kraid killed"][2]}, "blips": {"blip": 1}}
    assert (tmp_path / "milestones" / "kraid-killed-1234.state").read_bytes() == segment.milestones["kraid killed"][1]
    assert (tmp_path / "milestones" / "kraid-killed-1234.png").read_bytes().startswith(b"\x89PNG")
    said = capsys.readouterr().out
    assert "MILESTONE kraid killed at 1,234 frames" in said and "BLIP blip" in said


def test_metroids_milestones_are_the_games_own_death_flags():
    assert MILESTONES["kraid killed"] is kraid_dead
