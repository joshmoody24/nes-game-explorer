import os
import tempfile

# Tests run go_explore in subprocesses: they write facts to a throwaway database, never the machine's real one.
os.environ["EXPLORER_FACTS"] = os.path.join(tempfile.mkdtemp(), "facts.sqlite")  # never a value left in the shell

# Three tests play real chunks in subprocesses (~5 of the suite's 6 minutes). `-m "not slow"` is the quick loop while
# editing; the whole suite runs before a push.
SLOW = {"test_a_fork_resumes_a_snapshot_of_a_run", "test_a_run_survives_kill_9_mid_chunk"}


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: plays real chunks in subprocesses")


def pytest_collection_modifyitems(items):
    import pytest
    for item in items:
        if item.name in SLOW or "chain" in getattr(item, "fixturenames", ()):
            item.add_marker(pytest.mark.slow)
