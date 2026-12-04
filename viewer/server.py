"""
The exploration viewer: a local web page over runs' facts (runs/<run>/facts.sqlite, see facts.py; make one for an
older run with python -m viewer.extract <run>).
Start (on the unit, from the repo root):
  LONG="exploration viewer" LONG_MINUTES=720 nice -n 10 tools/capped 4G nix develop -c python -m viewer.server
Then on the laptop: ssh -N -L 8765:localhost:8765 unit, and open http://localhost:8765
"""
import functools
import json
import sqlite3
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import facts
from viewer import queries
from viewer.pictures import Pictures

RUNS = Path("runs")
PORT = 8765
PAGE = Path(__file__).with_name("index.html")


def runs():
    return sorted(str(f.parent.relative_to(RUNS)) for pattern in ("*/facts.sqlite", "*/*/facts.sqlite") for f in RUNS.glob(pattern))


def connect(run):
    assert run in runs(), f"no facts for run {run}"
    return sqlite3.connect(f"file:{facts.path(RUNS / run)}?mode=ro", uri=True, check_same_thread=False)


@functools.lru_cache(maxsize=8)
def summary(run, modified):
    return json.dumps(queries.summary(connect(run))).encode()


class Handler(BaseHTTPRequestHandler):
    pictures = None

    def do_GET(self):
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            routes = {
                "/": lambda: (PAGE.read_bytes(), "text/html"),
                "/api/runs": lambda: (json.dumps(runs()).encode(), "application/json"),
                "/api/summary": lambda: (summary(query["run"], facts.path(RUNS / query["run"]).stat().st_mtime), "application/json"),
                "/api/tiles": lambda: (json.dumps(self.pictures.tiles(connect(query["run"]), RUNS / query["run"])).encode(), "application/json"),
                "/api/tile": lambda: ((RUNS / query["run"] / "viewer" / "tiles" / f"{int(query['row'])}.png").read_bytes(), "image/png"),
                "/api/cell": lambda: (json.dumps(queries.saves_in_cell(connect(query["run"]), int(query["x"]), int(query["y"]))).encode(), "application/json"),
                "/api/save": lambda: (json.dumps(queries.save(connect(query["run"]), int(query["row"]))).encode(), "application/json"),
                "/api/shot": lambda: (self.pictures.shot(connect(query["run"]), RUNS / query["run"], int(query["row"])), "image/png"),
            }
            if url.path not in routes:
                return self.send_error(404)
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
    Handler.pictures = Pictures()
    print(f"viewer on http://localhost:{PORT} ({len(runs())} runs with facts)", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
