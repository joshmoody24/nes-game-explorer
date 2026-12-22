"""
The exploration viewer: a local web page over the facts database (facts.py): experiments and runs, newest first, and
for each run its map with its tries replayed.
Start on the unit: viewer/serve.sh (a user service under a 4G cap).
Then on the laptop: ssh -N -L 8765:localhost:8765 unit, and open http://localhost:8765
"""
import ctypes
import gzip
import os
import json
import sys
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np

import facts
import states
from viewer import queries
from viewer.pictures import Pictures

PORT = int(os.environ.get("VIEWER_PORT", 8765))
PAGE = Path(__file__).with_name("index.html")
# A real map of Metroid's rooms, drawn faintly under the discovered map (a grading lens). Kept out of git: it carries
# someone else's copyright, so it is only served when the machine has it.
REFERENCE_MAP = Path("cache/reference-map.png")


def connect(**options):
    """Read-only: the viewer never writes the facts."""
    return facts.reader(**options)


class LastLooked:
    """The history of the last run looked at (queries.History), until it has more tries: pages ask about one run many
    times, and a long run takes a minute to read. Held for one query at a time."""

    def __init__(self):
        self.lock, self.shown, self.history, self.used = threading.Lock(), None, None, 0

    @contextmanager
    def of(self, run):
        with self.lock:
            shown = (run, version(run)["last_try"])
            if shown != self.shown:
                self.shown = self.history = None  # the old one's memory goes first
                self.history = queries.History(connect(check_same_thread=False), run)
                self.shown = shown
            yield self.history
            self.used = time.monotonic()

    def let_go(self, after_seconds):
        """Frees the history if nobody asked about it for that long: gen19's takes 2 GB."""
        with self.lock:
            if self.history is not None and time.monotonic() - self.used >= after_seconds:
                self.shown = self.history = None
                ctypes.CDLL(None).malloc_trim(0)


LAST_LOOKED = LastLooked()


def asked(query, run, *more):
    with LAST_LOOKED.of(run) as history:
        return query(history, *more)


SUMMARIES = {}  # run -> (its last try, the summary's JSON, its tries packed): one per run, redone when it has more tries
SUMMARIES_LOCK = threading.Lock()
SUMMARIES_KEPT = 4
WARM_EVERY_SECONDS = 30
HELD_IDLE_SECONDS = 600
# The tries as columns of little-endian numbers, one after another (the page reads them as typed arrays): JSON of a
# 1.2M-try run was 33 MB and 9 s.
TRY_COLUMNS = (("try_cell", "<i4"), ("try_frames", "<u4"), ("try_new", "<u2"), ("try_died", "u1"))


def version(run):
    """What tells a page its run has moved on: its last try (a chain writes its tries at the end of each chunk)."""
    connection = connect()
    return {"last_try": facts.next_key(connection, run, "tries") - 1, "ended_at": facts.run_row(connection, run)["ended_at"]}


def summary(run):
    """(JSON of the run's map and timeline, gzipped tries packed as TRY_COLUMNS), cached until the run has more tries."""
    last_try = version(run)["last_try"]
    with SUMMARIES_LOCK:
        if SUMMARIES.get(run, (None,))[0] != last_try:
            SUMMARIES.pop(run, None)
            whole = asked(queries.summary, run)
            packed = b"".join(np.ascontiguousarray(whole.pop(name), kind).tobytes() for name, kind in TRY_COLUMNS)
            SUMMARIES[run] = (last_try, gzip.compress(json.dumps(whole).encode(), 1), gzip.compress(packed, 1))
            while len(SUMMARIES) > SUMMARIES_KEPT:  # the oldest made goes first
                SUMMARIES.pop(next(iter(SUMMARIES)))
        return SUMMARIES[run][1:]


def keep_warm():
    """Rebuilds a cached summary as soon as its run writes more tries, starting with the run that wrote last (a chain
    sets ended_at at each chunk), so a page finds it ready: a 1.6M-try run takes ~7 s to summarize."""
    latest = connect().execute("SELECT id FROM runs ORDER BY coalesce(ended_at, started_at) DESC LIMIT 1").fetchone()
    if latest is not None:
        summary(latest[0])
    while True:
        time.sleep(WARM_EVERY_SECONDS)
        LAST_LOOKED.let_go(HELD_IDLE_SECONDS)
        for run in list(SUMMARIES):
            try:
                summary(run)
            except Exception as error:
                print(f"keeping run {run} warm failed: {error!r}", file=sys.stderr, flush=True)


class Handler(BaseHTTPRequestHandler):
    pictures = None

    def do_GET(self):
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        number = lambda name: int(query[name])
        as_json = lambda value: (json.dumps(value).encode(), "application/json")
        routes = {
            "/": lambda: (PAGE.read_bytes(), "text/html"),
            "/api/home": lambda: as_json(queries.home(connect())),
            "/api/summary": lambda: (summary(number("run"))[0], "application/json+gzip"),
            "/api/tries": lambda: (summary(number("run"))[1], "application/octet-stream+gzip"),
            "/api/version": lambda: as_json(version(number("run"))),
            "/api/reference-map": lambda: (REFERENCE_MAP.read_bytes() if REFERENCE_MAP.exists() else None, "image/png"),
            "/api/tiles": lambda: as_json(asked(self.pictures.tiles, queries.map_runs(connect(), number("run"))[-1])),
            "/api/tile": lambda: (self.pictures.tile(number("run"), number("row")), "image/png"),
            "/api/cell": lambda: as_json(asked(queries.saves_in_cell, number("run"), number("x"), number("y"))),
            "/api/save": lambda: as_json(asked(queries.save, number("run"), number("row"))),
            "/api/shot": lambda: (self.pictures.shot(connect(), number("run"), number("row")), "image/png"),
        }
        if url.path not in routes:
            return self.send_error(404)
        try:
            body, kind = routes[url.path]()
        except Exception as error:
            print(f"{self.path} failed: {error!r}", file=sys.stderr, flush=True)
            return self.send_error(500, repr(error))
        if body is None:
            return self.send_error(404)
        self.send_response(200)
        gzipped = kind.endswith("+gzip")
        self.send_header("Content-Type", kind.removesuffix("+gzip"))
        if gzipped:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=3600" if kind == "image/png" else "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def begin(cache):
    states.use(connect(check_same_thread=False))  # its own connection may write: it adds today's tables to an old file
    Handler.pictures = Pictures(cache)


if __name__ == "__main__":
    begin(facts.DATABASE.parent / "viewer")
    threading.Thread(target=keep_warm, daemon=True).start()
    print(f"viewer on http://localhost:{PORT}, facts from {facts.DATABASE}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
