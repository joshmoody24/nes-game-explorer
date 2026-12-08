"""
Long-lived explorers. go_explore --serve keeps its archive in memory and explores one chunk per order, so a chunk
doesn't rebuild the archive from the facts: that read every row the run ever wrote, and took about half of gen16's
time by its end. An order is the chunk's go_explore command line. A server takes only orders that match its own
command apart from the per-chunk flags (ORDER_FLAGS) and that run its code; for any other, it quits and run() starts a
new one, which resumes from the facts as after a crash.

A server quits when the process that owns it is gone (EXPLORER_OWNER: run.py sets itself, so a chain's archive outlives
each chain.py step), or when an order fails.
"""
import json
import os
import socket
import subprocess
import sys
import time
import traceback
from contextlib import contextmanager

ORDER_FLAGS = ("--seed", "--chunk", "--minutes", "--max-frames", "--generation", "--focus-share", "--keep-from", "--resume")
OWNER_POLL_SECONDS = 5


def identity(command, cwd):
    """What a server must share with an order: the command without its folder and ORDER_FLAGS, the code's commit (a
    server never runs an order for other code: run.py moves a run's code between chunks), the game and the owner (a
    server left by a killed run.py never takes a restarted one's chunk)."""
    rest = _arguments(command)[1:]
    dropped = (*ORDER_FLAGS, "--serve")
    fixed = [a for k, a in enumerate(rest) if a not in dropped and (k == 0 or rest[k - 1] not in dropped)]
    described = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=cwd, capture_output=True, text=True)
    if described.returncode or not described.stdout.strip():
        raise RuntimeError(f"no code version for a served explorer in {cwd}: {described.stderr.strip()}")
    code = described.stdout.strip()
    return json.dumps([fixed, code, os.environ.get("EXPLORER_GAME"), os.environ.get("EXPLORER_OWNER")])


def _arguments(command):
    """go_explore's arguments in a command line (its folder first)."""
    return command[next(k for k, a in enumerate(command) if a.endswith("go_explore.py")) + 1:]


def address(name):
    """An abstract socket (Linux): no file to clean up, and no path length limit."""
    return "\0explorer-served-" + name


def run(name, command, cwd, log=None):
    """Runs a chunk's go_explore command on the server called name, starting one first if none takes it. log: a file
    for what the chunk prints (default: this process's stderr). Whether the chunk finished."""
    os.environ.setdefault("EXPLORER_OWNER", str(os.getpid()))
    if log:
        open(log, "w").close()
    reply = _order(name, command, cwd, log)
    if reply is None:
        with open(log or os.devnull, "a") as out:
            server = subprocess.Popen([*command, "--serve", name], cwd=cwd, stdout=out if log else subprocess.DEVNULL, stderr=out if log else None)
        reply = _order(name, command, cwd, log, server)
    return bool(reply and reply["ok"])


def _order(name, command, cwd, log, starting=None):
    """The server's reply to the order, or None: no server, or it refused the order (and quit). starting: a server just
    started, waited for while it sets up (a resume can take minutes)."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        while True:
            try:
                connection.connect(address(name))
                break
            except (ConnectionRefusedError, FileNotFoundError):
                if starting is None or starting.poll() is not None:
                    return None
                time.sleep(0.5)
        connection.sendall((json.dumps({"command": command, "identity": identity(command, cwd), "log": log}) + "\n").encode())
        line = connection.makefile().readline()
    reply = json.loads(line) if line else {"ok": False}  # no reply: the server died during the chunk
    return None if reply.get("refused") else reply


def serve(name, take):
    """Takes orders on name, each by take(its command's arguments), until the owner is gone, an order isn't this
    server's (it quits so run() starts the right one) or one fails (it quits: a rebuild from the facts starts clean)."""
    mine = identity(sys.argv, os.getcwd())
    owner = int(os.environ.get("EXPLORER_OWNER") or os.getppid())
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(address(name))
        listener.listen()
        listener.settimeout(OWNER_POLL_SECONDS)
        while _alive(owner):
            try:
                connection, _ = listener.accept()
            except socket.timeout:
                continue
            with connection:
                connection.settimeout(None)
                order = json.loads(connection.makefile().readline())
                if order.get("stop"):
                    connection.sendall(b'{"ok": true}\n')
                    return
                if order["identity"] != mine:
                    print(f"served {name}: an order not mine, quitting so a new explorer takes it\n  order's: {order['identity']}\n  mine:    {mine}",
                          file=sys.stderr, flush=True)
                    listener.close()  # free the name first: the client starts the right server as soon as it hears
                    connection.sendall(b'{"refused": true}\n')
                    return
                with _printing_to(order["log"]):
                    try:
                        take(_arguments(order["command"]))
                    except BaseException:
                        traceback.print_exc()
                        connection.sendall(b'{"ok": false}\n')
                        raise
                connection.sendall(b'{"ok": true}\n')


def stop(name):
    """Ends the server called name, if one is up: its archive goes, and its next order resumes from the facts."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        try:
            connection.connect(address(name))
        except (ConnectionRefusedError, FileNotFoundError):
            return False
        connection.sendall(b'{"stop": true}\n')
        return bool(connection.makefile().readline())


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


@contextmanager
def _printing_to(log):
    """stdout and stderr into log for the order (None: where they were)."""
    if not log:
        yield
        return
    sys.stdout.flush()
    sys.stderr.flush()
    saved = [os.dup(1), os.dup(2)]
    with open(log, "a") as out:
        os.dup2(out.fileno(), 1)
        os.dup2(out.fileno(), 2)
    try:
        yield
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        for fd, copy in zip((1, 2), saved):
            os.dup2(copy, fd)
            os.close(copy)
