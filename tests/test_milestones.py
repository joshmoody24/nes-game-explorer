"""A milestone (GameProfile.milestones, e.g. Kraid's death) counts when a try turns it true and leaves a state where
it lasts; go_explore saves the state and a screenshot of its first frame. A bench once read Kraid's hit points
dropping 94 to 0 in one try as a kill (Dec 19-20)."""
import dataclasses
import json
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import explorers
import go_explore
import grading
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


def test_a_try_tells_how_long_each_milestone_held_and_whether_to_its_end(monkeypatch):
    end = Settings().steps_per_segment * explorers.GAME.long_try_factor
    _, segment = tried(monkeypatch, {"steady": true_on(range(40, end)), "blip": true_on({10, 11, 12, 30}),
                                     "already": true_on(range(-1, end))})
    length = len(segment.actions)
    assert {name: (since, held, end is not None) for name, (since, _, held, end) in segment.milestones.items()} == {
        "steady": (40, length - 40, True), "blip": (10, 3, False)}  # its longest run; still true at the end it would have counted


def noted(monkeypatch, tmp_path, test):
    """(what go_explore notes of a try whose milestone "kraid killed" held from step 5 to its end, the try); test: asked of it afterwards."""
    emulator, found = tried(monkeypatch, {"kraid killed": true_on(range(5, 10 ** 6)), "blip": true_on({3})})
    monkeypatch.setattr(go_explore, "GAME", dataclasses.replace(go_explore.GAME, milestones={"kraid killed": test}))
    return go_explore.noted_milestones(tmp_path, emulator, found, [], 1234), found


def test_a_proved_milestone_is_saved_with_a_screenshot_of_its_first_frame(monkeypatch, tmp_path, capsys):
    told, segment = noted(monkeypatch, tmp_path, lambda memory: True)
    assert json.loads(json.dumps(told)) == {"milestones": {"kraid killed": segment.milestones["kraid killed"][2]}, "blips": {"blip": 1}}
    assert (tmp_path / "milestones" / "kraid-killed-1234.state").read_bytes() == segment.milestones["kraid killed"][1]
    assert (tmp_path / "milestones" / "kraid-killed-1234.png").read_bytes().startswith(b"\x89PNG")
    said = capsys.readouterr().out
    assert "MILESTONE kraid killed at 1,234 frames" in said and "BLIP blip" in said


def test_a_milestone_that_is_gone_3_s_after_the_try_is_a_blip(monkeypatch, tmp_path, capsys):
    told, found = noted(monkeypatch, tmp_path, true_on({-1}))
    assert told == {"blips": {"blip": 1, "kraid killed": found.milestones["kraid killed"][2]}} and not (tmp_path / "milestones").exists()
    assert "MILESTONE" not in capsys.readouterr().out


@pytest.mark.parametrize("boss", ["kraid", "ridley"])
def test_a_boss_who_dies_with_her_is_no_milestone_and_no_furthest_save(boss, tmp_path):
    """Over the hard spot's stored states: his death flag is up in some where she dies a moment later."""
    from metroid.cases import CASES
    from metroid.grading import progress
    folder, case = Path.home() / "explorer/starts/metroid/known", next(case for case in CASES if case["name"] == boss)
    if not folder.exists():
        pytest.skip("no stored states on this machine")
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    lives, dies = ([(folder / f"{name}.state").read_bytes() for name in case[kind]] for kind in ("yes", "no"))
    killed = MILESTONES[f"{boss} killed"]
    dying = [state for state in dies if killed(emulator.memory(state))]
    assert dying  # else this shows nothing
    def told(end, *kept):
        segment = SimpleNamespace(milestones={f"{boss} killed": (0, lives[0], 1, end)}, died=True)
        return list(go_explore.noted_milestones(tmp_path, emulator, segment, [SimpleNamespace(state=state) for state in kept], 1))
    assert [told(state) for state in lives + dying] == [["milestones"]] * len(lives) + [["blips"]] * len(dying)
    # She dies later in the try, or it is a new game by its end: told now or never, as every later try from the kept save starts with him dead.
    assert told(dying[0], dying[0], lives[0]) == told(None, lives[0]) == ["milestones"] and told(dying[0], dying[0]) == told(None) == ["blips"]
    def furthest(*saves):
        archive = SimpleNamespace(rooms=SimpleNamespace(order={("room", 0, 0): 1}), active=SimpleNamespace(view=lambda: np.ones(len(saves), bool)), places=[("scroll", 0, 0, 0, 0)] * len(saves),
                                  states=SimpleNamespace(live=lambda i: True), paths=[0] * len(saves), state=saves.__getitem__, routes=SimpleNamespace(buttons=lambda path: b""))
        reached = grading.save_furthest(tmp_path, archive, emulator)
        return reached and (reached, (tmp_path / "furthest.state").read_bytes())
    assert furthest(lives[0], *dying) == (progress(emulator.memory(lives[0])), lives[0]) and furthest(*dying) is None


def test_metroids_milestones_are_the_games_own_death_flags():
    assert MILESTONES["kraid killed"] is kraid_dead
