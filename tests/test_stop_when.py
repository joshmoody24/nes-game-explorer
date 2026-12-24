"""What a chunk announces, in real chunks with a made-up hard spot and milestone: what stops one (--stop-when), what is told, and that being asked changes nothing."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import facts
import refcheck
import states

START = "cache/col11-bottom.state"
CHUNK = """
import dataclasses, itertools, sys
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
                               "--start-state", START, "--workers", "1", "--facts", str(file), *options], check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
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


def test_a_run_stops_when_the_game_is_beaten_and_says_so_unless_it_was_told_to_stop_there(chunk):
    beaten = "go_explore.BEATEN = type('every place', (), {'__eq__': lambda *_: True})()"
    assert "stopping: the game is beaten" in chunk("False", beaten)[0]
    assert "stopping: --stop-when the spot passed" in chunk("True", beaten)[0]  # asked first: a race told to stop at the escape would miss its pass


def test_a_milestone_only_a_kept_save_proves_is_told(chunk):
    false_again = f"""
finished, state = go_explore.Explorers.finished, open({START!r}, "rb").read()
def reaching(self):
    for worker, segment in finished(self):
        segment.milestones = {{"a step": (0, state, 1, None)}}
        yield worker, segment
go_explore.Explorers.finished = reaching
go_explore.GAME = go_explore.held.GAME = dataclasses.replace(go_explore.GAME, milestones={{"a step": lambda memory: True}})
"""
    said, _, folder = chunk(changed=false_again, options=())
    assert "MILESTONE a step" in said and any((folder / "milestones").iterdir())
    reached, held = re.search(r"  a step: reached by ([\d,]+) tries", said), re.search(r"  a step ([\d,]+) \(", said)
    assert int(reached[1]) >= 1 and int(held[1].replace(",", "")) > 1  # every live save holds it


def test_a_table_that_fails_is_a_line_and_the_chunk_is_kept_whole(chunk):
    _, plain, _ = chunk(options=())
    said, facts_kept, _ = chunk(changed="go_explore.held.table = lambda *_: 1 / 0", options=())
    assert "NO TABLE" in said and "ZeroDivisionError" in said and "asked" in said  # it went on to its end
    assert facts_kept == plain
