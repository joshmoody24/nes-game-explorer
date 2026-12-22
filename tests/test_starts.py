"""A start (starts.py) is the run's archive as it stood, and goes on as the run's own facts do."""
import os
import subprocess

import numpy as np
import pytest

import facts
import go_explore
import replay
import starts
import states
from archive import Archive
from choice import Choice
from emulator import Emulator
from explorers import ROM


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    """(facts file, run id) of a run of two chunks."""
    file = tmp_path_factory.mktemp("run") / "facts.sqlite"
    play = lambda *extra: subprocess.run(["python", "-u", "go_explore.py", "test-starts", "--minutes", "3", "--segments", "300", "--workers", "2",
                                          "--refill-prior", "--facts", str(file), *extra], check=True, capture_output=True)
    play("--seed", "1")
    play("--seed", "2", "--resume", "1", "--chunk", "1")
    return file, 1


def weights(archive):
    return Choice(archive).weights(np.flatnonzero(archive.active.view()))


@pytest.mark.slow
def test_a_start_is_the_archive_the_facts_replay_to(run, tmp_path):
    file, run = run
    connection = facts.connect(file)
    states.use(connection)
    archive = replay.replayed(connection, run)
    starts.extract(file, run, facts.frames_so_far(connection, run), tmp_path / "start.sqlite", processes=2)
    fork = facts.connect(tmp_path / "fork.sqlite")
    states.use(fork)
    opened_run, opened = starts.opened(tmp_path / "start.sqlite", fork)
    assert opened_run == run and go_explore.fingerprint(opened) == go_explore.fingerprint(archive)
    assert np.array_equal(weights(opened), weights(archive))
    live = np.flatnonzero(archive.active.view()).tolist()
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    assert all(np.array_equal(emulator.memory(opened.state(i)).copy(), emulator.memory(archive.state(i))) for i in live)
    mine, theirs = opened.tally, archive.tally
    assert mine.keys() == theirs.keys() and mine["steps"] == theirs["steps"]
    assert all(np.array_equal(mine[name], theirs[name]) for name in ("origin", "up", "down", "small", "cleared"))
    assert all(np.array_equal(mine[name][room], held) for name in ("away", "refilled") for room, held in theirs[name].items())
    states.use(None)


@pytest.mark.slow
def test_a_start_this_code_names_differently_is_refused(run, tmp_path):
    file, run = run
    starts.extract(file, run, 100_000, tmp_path / "start.sqlite", processes=2)
    fork = facts.connect(tmp_path / "fork.sqlite")
    _, opened = starts.opened(tmp_path / "start.sqlite", fork)
    opened.crowds.renamed = opened.crowds.__dict__.pop("tried_at")
    with pytest.raises(SystemExit, match="Crowds|crowds.*renamed.*tried_at"):
        starts.check_names(opened, Archive(states=states.Store(None)))
    states.use(None)
