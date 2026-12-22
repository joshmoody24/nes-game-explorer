"""A chunk's memory breakdown (memory_use) names the main process's biggest parts and reads as one flat resources line."""
import types

import memory_use
import run
from archive import Archive
from states import Store


def test_the_breakdown_names_the_biggest_parts_and_the_resources_line_lists_them():
    archive = Archive(states=Store(None))
    archive.hoard_list = "1,2"
    for k in range(5):
        archive.offer(("scroll", 2, 1, 40 + k, 17), b"", (k, 0))
    rows = [(1, row, "place text") for row in range(100_000)]
    journal = types.SimpleNamespace(unwritten_bytes=lambda: memory_use.rows_bytes(rows))
    memory = memory_use.breakdown(archive, journal, [], "no-such-snapshots")
    assert memory["main GB"] > 0 and memory["workers GB"] == 0 and memory["snapshots GB"] == 0
    biggest = memory["main's biggest GB"]
    assert list(biggest)[0] == "unwritten facts" and len(biggest) == 3
    assert biggest["unwritten facts"] == round(memory_use.rows_bytes(rows) / 1e9, 2) > 0
    line = run.memory_at_end({"memory": memory})
    assert line["main's biggest GB"].startswith("unwritten facts ") and line["main GB"] == memory["main GB"]
    assert run.memory_at_end({}) == {}
