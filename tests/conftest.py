import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.append(str(Path(__file__).resolve().parent.parent))
# A test's job would otherwise sweep the machine's real folder, whose trash is then gone for good, and count in its real ledger.
os.environ["EXPLORER_HOME"] = tempfile.mkdtemp()
os.environ["EXPLORER_WRITES"] = tempfile.mkdtemp()
os.environ["EXPLORER_MEMORY_GB"] = "1000"  # other jobs' limits may not keep a test's job from starting
for ours in ("LONG", "LONG_MINUTES", "WRITE_GB", "WAIT_FOR_MEMORY", "REPORT_TO"):  # told to the tools/capped around the tests, not to theirs
    os.environ.pop(ours, None)


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: waits for half a minute")


@pytest.fixture(autouse=True, scope="session")
def nothing_of_the_machines_own():
    import write_budget
    assert str(write_budget.HOME) == os.environ["EXPLORER_HOME"]
