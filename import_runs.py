"""
One-time import of runs from before the facts (facts.py) into runs/explorer.sqlite, from the list in imports.tsv
(tab-separated: name, kind, parts, purpose; # starts a comment):
    chain     a run from its kept chunks' checkpoints, in order (e.g. gen6/c07,gen6/f07): one run. A focused chunk's
              first saves are copies of its chunk's (run.focus_rows), so they keep their rows.
    snapshot  a forkbench snapshot (runs/bench/<name>): a runs row naming the run it is a copy of; no saves of its own.
    rung      a forkbench rung: a runs row for its start state, on the run whose save's route it follows; no saves.
What a checkpoint doesn't keep is left NULL: when saves were found or retired, which save each replaced, when tries
were chosen, their pools, deaths and workers. A chunk's checkpoint only lists its own tries (segments.npz), and saves
resumed into it from earlier chunks have no parent; their attention history (times chosen, children) is lost.
States of live saves are copied into the database.
Usage: python import_runs.py [imports.tsv] [--only name]
"""
import argparse
import json
import os
import socket
import zlib
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np

import checkpoints
import facts
from emulator import Emulator
from explorers import ROM
from journal import Journal
from routes import Routes, from_paths

RUNS = Path("runs")


def focus_rows(saved, share):
    """The rows of a chunk's checkpoint (saved) that its focused chunk starts from, in order: live saves in the share of
    rooms with the most recent finds."""
    from places import room_of
    listed = list(saved.get("room_order") or {})
    rooms = [r for r in dict.fromkeys(room_of(p) for p in saved["places"] if p is not None) if r not in set(listed)] + listed  # unlisted: oldest
    rank = {room: i for i, room in enumerate(rooms)}
    newest = len(rooms) * (1 - share)
    return [i for i, p in enumerate(saved["places"]) if p is not None and saved["states"].live(i) and rank[room_of(p)] >= newest]


def entries(file):
    for line in Path(file).read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            name, kind, parts, purpose = line.split("\t")
            yield name, kind, [p for p in parts.split(",") if p], purpose


def started_at(path):
    return datetime.fromtimestamp(Path(path).stat().st_mtime).astimezone().isoformat(timespec="seconds")


def as_archive(saved, rows):
    """A checkpoint's data, shaped as the archive Journal reads (rows: each save's row in the run)."""
    count = len(saved["places"])
    routes, paths = (Routes.from_data(saved), saved["paths"]) if "route_tail" in saved else from_paths(saved["paths"])
    states = saved["states"]
    if not hasattr(states, "live"):  # checkpoints before Dec 2 held a list of states
        states = _ListStates(states)
    return SimpleNamespace(
        places=saved["places"], positions=saved.get("positions") or [None] * count, rows=rows, replaces=[-1] * count,
        parents=saved.get("parents") or [-1] * count, generations=saved.get("generations") or [0] * count,
        paths=paths, routes=routes, supplies=saved.get("supplies") or [()] * count, look_of=saved.get("look_of") or [-1] * count,
        look_ids=saved.get("look_ids") or {}, styles=saved.get("styles") or [None] * count, states=states,
        anchor_log=saved.get("anchor_log") or list((saved.get("anchors") or {}).items()), retired_rows=[],
        tally=saved.get("tally"), hoarded=saved.get("hoarded") or "", next_row=0)


class _ListStates(list):
    def live(self, i):
        return bool(self[i])


def import_chunk(connection, run, chunk, part, emulator, rows_before=None):
    """One chunk's checkpoint into run. rows_before: for a focused chunk, the rows its first saves were copied from.
    Returns the checkpoint's data and each of its saves' row in the run."""
    saved = checkpoints.load(RUNS / part / "checkpoint.pkl.z", raw_states=False)
    count = len(saved["places"])
    copied = rows_before or []
    first = connection.execute("SELECT coalesce(max(row) + 1, 0) FROM saves WHERE run = ?", (run,)).fetchone()[0]
    rows = copied + list(range(first, first + count - len(copied)))
    archive = as_archive(saved, rows)
    journal = Journal(connection, run, chunk, archive, emulator, adopt=False)
    for i in range(len(copied), count):
        journal.save(i, None)
    archive.retired_rows += [rows[i] for i in range(count) if not archive.states.live(i)]
    journal.taken(None)
    segments = np.load(RUNS / part / "segments.npz")
    for start, new_places, frames_at_end in zip(segments["start"].tolist(), segments["new_places"].tolist(),
                                                np.cumsum(segments["frames"]).tolist()):
        journal.tried(journal.choose(), start, None, None, None, frames_at_end, new_places)
    journal.write(int(np.sum(segments["frames"])))
    return saved, rows


def chunk_number(part):
    """As run.py numbers them: 2 per chunk, the focused one odd; 0 for a run that isn't a chain."""
    last = part.split("/")[-1]
    return 2 * int(last[1:]) + (last[0] == "f") if last[0] in "cf" and last[1:].isdigit() else 0


def import_chain(connection, name, parts, purpose, emulator):
    first = RUNS / parts[0]
    config = json.loads((first / "config.json").read_text())
    settings_file = RUNS / name / "settings.json"
    settings = json.loads(settings_file.read_text()) if settings_file.exists() else config
    run = facts.new_run(connection, purpose, name=name, settings=settings, code=config.get("code"), started_at=started_at(first / "config.json"),
                        start_kind="state file" if config.get("start_state") else "power-on", start_detail=config.get("start_state"),
                        machine=socket.gethostname())
    previous = None
    for part in parts:
        subset = RUNS / part / "subset_size"
        rows_before = None
        if subset.exists():
            assert previous is not None, f"{part} is a focused chunk: list its chunk before it"
            share = json.loads(settings_file.read_text())["focus_share"]
            copied = focus_rows(previous[0], share)[:int(subset.read_text())]
            rows_before = [previous[1][i] for i in copied]
        previous = import_chunk(connection, run, chunk_number(part), part, emulator, rows_before)
        saved = previous[0]
        print(f"{name}: {part} imported ({len(saved['places'])} saves)", flush=True)
    metrics = (RUNS / parts[-1] / "metrics.jsonl").read_text().splitlines()
    frames = connection.execute("SELECT max(frames_at_end) FROM tries WHERE run = ?", (run,)).fetchone()[0]
    facts.update_run(connection, run, ended_at=started_at(RUNS / parts[-1] / "metrics.jsonl"),
                     outcome=json.loads(metrics[-1]) | {"frames": frames, "imported from": parts})
    return run


def import_bench(connection, name, kind, purpose):
    bench = json.loads((RUNS / name / "bench.json").read_text())
    parent = connection.execute("SELECT max(id) FROM runs WHERE name IN (?, ?)", (bench["source"], bench["source"].split("/")[0])).fetchone()[0]
    detail = (f"{bench['source']} save {bench['save']}, step {bench['step']} of its route; state {bench['start_state']}" if kind == "rung"
              else f"snapshot of {bench['source']} (states in {bench['store']})")
    return facts.new_run(connection, purpose, name=name, settings=bench, start_kind="run", start_detail=detail, parent_run=parent,
                         started_at=started_at(RUNS / name / "bench.json"), machine=socket.gethostname())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("file", nargs="?", default="imports.tsv")
    parser.add_argument("--only", help="import just this name")
    parser.add_argument("--facts", default=str(facts.DATABASE))
    args = parser.parse_args()
    connection = facts.connect(args.facts)
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    for name, kind, parts, purpose in entries(args.file):
        if args.only and name != args.only:
            continue
        if connection.execute("SELECT 1 FROM runs WHERE name = ?", (name,)).fetchone():
            print(f"{name}: already in the facts, skipped", flush=True)
            continue
        run = import_chain(connection, name, parts, purpose, emulator) if kind == "chain" else import_bench(connection, name, kind, purpose)
        print(f"{name}: run {run}", flush=True)


if __name__ == "__main__":
    main()
