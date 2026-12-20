"""A chunk's memory breakdown (memory_use) names the main process's biggest parts and reads as one flat resources line."""
import types

import numpy as np

import memory_use
import run
from archive import Archive
from states import Store
from value import Value


def test_the_breakdown_names_the_biggest_parts_and_the_resources_line_lists_them():
    archive = Archive(states=Store(None))
    archive.hoard_list = "1,2"
    for k in range(5):
        archive.offer(("scroll", 2, 1, 40 + k, 17), b"", (k, 0))
    value = Value()
    for row in range(3000):
        value.remember(row, np.arange(row, row + 4000).astype(np.uint8))
    journal = types.SimpleNamespace(rows={"saves": [(1, row, "place text") for row in range(100)]})
    memory = memory_use.breakdown(archive, value, journal, [], "no-such-snapshots")
    assert memory["main GB"] > 0 and memory["workers GB"] == 0 and memory["snapshots GB"] == 0
    biggest = memory["main's biggest GB"]
    assert list(biggest)[0] == "learned value" and len(biggest) == 3
    assert biggest["learned value"] == round(value.nbytes() / 1e9, 2) > 0
    line = run.memory_at_end({"memory": memory})
    assert line["main's biggest GB"].startswith("learned value ") and line["main GB"] == memory["main GB"]
    assert run.memory_at_end({}) == {}
