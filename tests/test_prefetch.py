"""Workers holding two tasks don't deadlock when big messages cross on a pipe (go_explore.PREFETCH, Dec 2: the main process
blocked sending a second task while the worker blocked sending its result; froze a 1M-save run until killed)."""
import signal
from multiprocessing.connection import wait

from explorers import UPDATES_PER_TASK, Explorers, Settings
from keep import Visit


def deadlocked(signal_number, frame):
    raise AssertionError("no progress within 90 s: deadlocked")


def test_two_tasks_per_worker_with_full_update_batches():
    signal.signal(signal.SIGALRM, deadlocked)
    signal.alarm(90)  # the deadlock blocks inside send(), so a timeout on reading results alone would hang
    # Long tries: results of many found states, bigger than a pipe holds, as a 1M-save run's workers send back.
    explorers = Explorers(2, Settings(steps_per_segment=6000), seed=1)
    start = open("cache/power-on.state", "rb").read()
    updates = [(("record", (0, 1, k), 5, k), Visit((), 10, 0)) for k in range(2 * UPDATES_PER_TASK)]  # two full batches each
    try:
        for _ in range(2):
            for worker in range(2):
                explorers.send(worker, 0, start, 0, ("scroll", 0, 0, 0, 0), (0, 0), None, updates)
        results = 0
        while results < 4:
            assert wait(explorers._connections, timeout=60), "no result within a minute: deadlocked"
            results += len(explorers.finished())
    finally:
        signal.alarm(0)
        explorers.close()
