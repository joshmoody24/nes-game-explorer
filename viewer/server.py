"""
The exploration viewer: a local web page over the facts database (facts.py): experiments and runs, newest first, and
for each run its map with its tries replayed.
Start on the unit: viewer/serve.sh (a user service under a 4G cap).
Then on the laptop: ssh -N -L 8765:localhost:8765 unit, and open http://localhost:8765
"""
import json
import sqlite3
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import facts
from viewer import queries
from viewer.pictures import Pictures

PORT = 8765
PAGE = Path(__file__).with_name("index.html")


def connect():
    """Read-only: the viewer never writes the facts."""
    return sqlite3.connect(f"file:{facts.DATABASE.resolve()}?mode=ro", uri=True, timeout=30)


SUMMARIES = {}  # run -> (its last try, the summary's JSON): one per run, redone when the run records more tries
SUMMARIES_LOCK = threading.Lock()
SUMMARIES_KEPT = 4


def version(run):
    """What tells a page its run has moved on: its last try (a chain writes its tries at the end of each chunk)."""
    last_try, ended_at = connect().execute("SELECT (SELECT max(try) FROM tries WHERE run = ?), ended_at FROM runs WHERE id = ?",
                                           (run, run)).fetchone()
    return {"last_try": last_try, "ended_at": ended_at}


def summary(run):
    last_try = version(run)["last_try"]
    with SUMMARIES_LOCK:
        if SUMMARIES.get(run, (None,))[0] != last_try:
            SUMMARIES.pop(run, None)
            SUMMARIES[run] = (last_try, json.dumps(queries.summary(connect(), run)).encode())
            while len(SUMMARIES) > SUMMARIES_KEPT:  # the oldest made goes first
                SUMMARIES.pop(next(iter(SUMMARIES)))
        return SUMMARIES[run][1]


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
            "/api/summary": lambda: (summary(number("run")), "application/json"),
            "/api/version": lambda: as_json(version(number("run"))),
            "/api/tiles": lambda: as_json(self.pictures.tiles(connect(), queries.map_runs(connect(), number("run"))[-1])),
            "/api/tile": lambda: (self.pictures.tile(number("run"), number("row")), "image/png"),
            "/api/cell": lambda: as_json(queries.saves_in_cell(connect(), number("run"), number("x"), number("y"))),
            "/api/save": lambda: as_json(queries.save(connect(), number("run"), number("row"))),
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
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=3600" if kind == "image/png" else "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    Handler.pictures = Pictures(facts.DATABASE.parent / "viewer")
    print(f"viewer on http://localhost:{PORT}, facts from {facts.DATABASE}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
