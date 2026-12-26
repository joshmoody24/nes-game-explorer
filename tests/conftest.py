# One maths thread per process: tests run side by side (tools/test), and every library taking every core made each
# test 2-5x slower there (and a quarter slower alone).
import one_thread  # noqa: F401  (first: before numpy loads)

import os
import tempfile

import pytest

# Tests run go_explore in subprocesses: they write facts to a throwaway database, never the machine's real one.
os.environ["EXPLORER_IN_MEMORY"] = "/no such folder"  # tools/test keeps the tests' files in /dev/shm, where a run keeps no replay file
os.environ["EXPLORER_WRITES"] = tempfile.mkdtemp()  # nor into the machine's ledger of writes: a capped test run counts them as its own
os.environ["EXPLORER_HOME"] = tempfile.mkdtemp()  # nor may a test's job measure or sweep the machine's real folder
os.environ["EXPLORER_MEMORY_GB"] = "1000"  # nor may other jobs' memory limits keep a test's job from starting
for ours in ("LONG", "LONG_MINUTES", "WRITE_GB", "WAIT_FOR_MEMORY", "REPORT_TO"):  # what the tests' own tools/capped was told isn't meant for theirs
    os.environ.pop(ours, None)
os.environ["EXPLORER_FACTS"] = os.path.join(tempfile.mkdtemp(), "facts.sqlite")  # never a value left in the shell

# These play real chunks in subprocesses (or many real tries), most of the suite's time: tools/test leaves them out,
# tools/test all runs them.
SLOW = {"test_a_fork_resumes_a_snapshot_of_a_run", "test_a_run_survives_kill_9_mid_chunk", "test_the_explorer_beats_the_whole_game_though_killed_on_the_way",
        "test_a_run_that_dreams_plays_as_it_always_did"}


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: plays real chunks in subprocesses")


@pytest.hookimpl(tryfirst=True)  # before pytest-xdist reads the groups
def pytest_collection_modifyitems(items):
    for item in items:
        chained = "chain" in getattr(item, "fixturenames", ())
        if chained:  # one worker plays the chain for all its tests (tools/test: --dist loadgroup), not each its own
            item.add_marker(pytest.mark.xdist_group("chain"))
        if chained or item.originalname in SLOW:
            item.add_marker(pytest.mark.slow)
