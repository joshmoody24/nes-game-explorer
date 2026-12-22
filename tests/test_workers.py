import os
import signal
import subprocess
import sys
import time
from pathlib import Path

JUDGING = """
import time
from explorers import Explorers, Settings
pool = Explorers(2, Settings(), 0).spare()
list(pool.map(time.sleep, [1, 1]))  # both started
pool.submit(time.sleep, 600)
print(*pool._processes, flush=True)
time.sleep(600)
"""


def test_a_killed_main_process_takes_its_judging_helpers_with_it():
    """One busy, one idle: the pool's helpers hold both ends of its pipes, so none sees them close (Dec 22: ~100 MB each, for good)."""
    main = subprocess.Popen([sys.executable, "-c", JUDGING], stdout=subprocess.PIPE, text=True, env=os.environ | {"PYTHONPATH": os.getcwd()})
    helpers = [int(pid) for pid in main.stdout.readline().split()]
    main.kill()
    main.wait()
    alive = lambda: [pid for pid in helpers if Path(f"/proc/{pid}").exists()]
    try:
        assert len(helpers) == 2
        deadline = time.time() + 5
        while alive() and time.time() < deadline:
            time.sleep(0.1)
        assert not alive()
    finally:
        for pid in alive():
            os.kill(pid, signal.SIGKILL)
