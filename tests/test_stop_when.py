"""--stop-when in real chunks, with a made-up hard spot: what stops one, and that being asked changes nothing."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import facts
import refcheck
import states

START = "cache/col11-bottom.state"
CHUNK = """
import itertools, sys
import go_explore, grading, marks
asked = itertools.count()
grading.hard_spots = lambda: {{"the spot": {{"name": "the spot", "looks_past": lambda memory: {looks_past}}}}}
{changed}
sys.argv = ["go_explore.py", *sys.argv[1:]]
go_explore.main()
print("asked", next(asked))
"""


@pytest.fixture
def chunk(tmp_path):
    """Plays a chunk that asks looks_past (an expression) of the spot: (what it printed, the fingerprint of its facts, its folder)."""
    if not Path(START).exists():
        pytest.skip("needs its start state")
    names = []

    def chunk(looks_past="False", changed="", segments=20, options=("--stop-when", "the spot")):
        names.append(f"test-stop-when-{os.getpid()}-{len(names)}")
        file = tmp_path / f"{names[-1]}.sqlite"
        said = subprocess.run([sys.executable, "-c", CHUNK.format(looks_past=looks_past, changed=changed), names[-1], "--minutes", "5", "--segments", str(segments), "--seed", "3",
                               "--start-state", START, "--workers", "1", "--facts", str(file), *options], check=True, capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": "0", "EXPLORER_FACTS": str(file)}).stdout
        connection = facts.connect(file)
        states.use(connection)
        return said, refcheck.fingerprint(connection, 1), Path("runs") / names[-1]
    yield chunk
    subprocess.run(["rm", "-rf", *(f"runs/{name}" for name in names)], check=True)


def test_a_false_crossing_at_every_save_changes_nothing_a_run_does(chunk):
    segments = 120
    _, plain, _ = chunk(options=(), segments=segments)
    said, asked, folder = chunk("next(asked) % 3 < 2", segments=segments)  # each save looks past, as it is kept and once the game plays, and has fallen back 3 s later
    saves = int(plain.split()[0])
    assert saves > segments  # so some tries kept several: she crossed between two finds of one try
    assert f"asked {3 * (saves - 1)}\n" in said and "stopping" not in said and not (folder / "goal.steps").exists()
    assert asked == plain


def test_a_run_stops_at_the_save_that_got_past_and_stores_it(chunk):
    said, _, folder = chunk("True")
    assert "stopping: --stop-when the spot passed" in said and (folder / "goal.state").exists() and (folder / "goal.steps").exists()


def test_a_save_put_there_by_a_restart_stops_a_run_only_if_the_game_is_beaten(chunk):
    restarts = "marks.restarted = lambda *_: True"
    said, _, folder = chunk("True", restarts)
    assert "stopping" not in said and not (folder / "goal.state").exists()
    assert "stopping: the game is beaten" in chunk("True", restarts + "; go_explore.BEATEN = type('every place', (), {'__eq__': lambda *_: True})()")[0]
