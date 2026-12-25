"""Workers holding two tasks don't deadlock when big messages cross on a pipe (go_explore.PREFETCH, Dec 2: the main process
blocked sending a second task while the worker blocked sending its result; froze a 1M-save run until killed)."""
import os
import pickle
import signal
import socket
from multiprocessing import get_context
from multiprocessing.connection import wait

from explorers import UPDATES_PER_TASK, Explorers, Settings
from keep import Visit


def pipe_holds(connection):
    """Bytes a send to the connection takes without blocking: a message under it couldn't deadlock."""
    with socket.socket(fileno=os.dup(connection.fileno())) as pipe:
        return pipe.getsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF)


def narrow_pipe(pipe=get_context("spawn").Pipe):
    """The narrowest the system makes: a short try's result fills it, as many found states fill a common one."""
    ends = pipe()
    for end in ends:
        with socket.socket(fileno=os.dup(end.fileno())) as one:
            one.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 0)
    return ends


def deadlocked(signal_number, frame):
    raise AssertionError("no progress within 90 s: deadlocked")


def test_two_tasks_per_worker_with_full_update_batches(monkeypatch):
    monkeypatch.setattr(get_context("spawn"), "Pipe", narrow_pipe)
    signal.signal(signal.SIGALRM, deadlocked)
    signal.alarm(90)  # the deadlock blocks inside send(), so a timeout on reading results alone would hang
    explorers = Explorers(2, Settings(), seed=1)
    start = open("cache/power-on.state", "rb").read()
    updates = []
    try:
        for _ in range(2):
            for worker in range(2):
                explorers.send(worker, 0, start, 0, ("scroll", 0, 0, 0, 0), (0, 0), None, updates)
            # The log up to a worker's first task is shared as a snapshot: only what follows crosses the pipe, a full batch.
            updates += [(("scroll", 0, 1, k, k), Visit((), 10, 0)) for k in range(UPDATES_PER_TASK)]
        results = []
        while len(results) < 4:
            assert wait(explorers._connections, timeout=60), "no result within a minute: deadlocked"
            results += explorers.finished()
        assert min(len(pickle.dumps(message)) for message in [updates, *results]) > pipe_holds(explorers._connections[0])
    finally:
        signal.alarm(0)
        explorers.close()
