"""
Every fork of a fork-bench snapshot, so a scorer can't leave one out silently: scorers take their forks from scored().
Usage: python -m checks.forks <facts.sqlite> <the snapshot's run id> [the fork names to score ...]
Lists every fork; given names to score, exits non-zero when they leave any fork out.
"""
import json
import sqlite3
import sys

import facts


def forks(connection, snapshot):
    """Every fork of snapshot, oldest first: its run id, name, frames run, and whether it finished and got through."""
    found = []
    for run, name, outcome in connection.execute("SELECT id, name, outcome FROM runs WHERE parent_run = ? AND name LIKE 'fork/%' ORDER BY id", (snapshot,)):
        outcome = json.loads(outcome) if outcome else {}
        facts.unpacked(connection, run, "tries", ("chosen_at_frames", "frames_at_end"))
        frames, = connection.execute("SELECT coalesce(max(frames_at_end) - min(chosen_at_frames), 0) FROM tries WHERE run = ?", (run,)).fetchone()
        found.append({"run": run, "name": name, "frames": frames, "finished": bool(outcome), "through": bool(outcome.get("through"))})
    return found


def scored(connection, snapshot, names):
    """The forks of snapshot named, which must be all of them: a score over some of a snapshot's forks is refused."""
    every = forks(connection, snapshot)
    left_out, unknown = [fork["name"] for fork in every if fork["name"] not in names], sorted(set(names) - {fork["name"] for fork in every})
    if left_out or unknown:
        raise SystemExit(f"snapshot {snapshot} has {len(every)} forks; the set to score leaves out {left_out or 'none'} and names {unknown or 'none'} that are not its forks")
    return every


def main(database, snapshot, *names):
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    for fork in forks(connection, int(snapshot)):
        print(f"{fork['name']} (run {fork['run']}): {fork['frames'] / 1e6:.1f}M frames, {'finished' if fork['finished'] else 'NOT finished'}, "
              f"{'through' if fork['through'] else 'not through'}")
    if names:
        scored(connection, int(snapshot), names)


if __name__ == "__main__":
    main(*sys.argv[1:])
