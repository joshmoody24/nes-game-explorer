"""
What a row costs the main explorer process, by structure (checks/main_memory.py), over a chunk of the real main loop on
the made-up game of tests/test_live_equals_rebuilt.py, shaped like a real chunk measured on Dec 8: about 100 hoarded
bytes that rarely change, so few saves hold supplies no other holds (12% of 13K rows), and a hoard list that loses
bytes as the run relearns. Run with -s for the tables.
"""
import numpy as np
import pytest

import go_explore
import hoard
from checks.main_memory import breakdown, per_row, table
from journal import Journal
from test_live_equals_rebuilt import Script, begun, ended

TRIES = 6000
pytestmark = pytest.mark.filterwarnings("ignore:invalid value encountered in divide")


class Busy(Script):
    width, height, supply_bytes = 250, 40, tuple(range(400, 500))
    listed_at_start, spent, pickup_chance = 100, (400, 401, 402), 0.002

    def relearn(self):
        if self.rng.random() < 0.02:
            self.hoard_list = ",".join(hoard.listed(self.hoard_list)[:-1])

    def spend(self, memory):
        if self.rng.random() < 0.3:
            b = self.rng.choice(self.spent)
            memory[b] = np.clip(int(memory[b]) + self.rng.integers(-1, 2), 0, 9)


@pytest.fixture(scope="module")
def sizes(tmp_path_factory):
    """Bytes per row by structure when a chunk's facts are about to be written (its peak), and bytes per save of the
    archive it is compacted to."""
    monkeypatch, measured, write = pytest.MonkeyPatch(), {}, Journal.write

    def measuring_write(journal, frames):
        measured["chunk"] = per_row({}, breakdown(journal.archive, journal), len(journal.archive.places))
        measured["relearned"] = len(journal.rows["hoardings"])
        write(journal, frames)
    monkeypatch.setattr(Journal, "write", measuring_write)
    script = Busy(0)
    explorer, connection, order = begun(script, tmp_path_factory.mktemp("facts") / "facts.sqlite", monkeypatch, segments=TRIES, keep="1000000")
    monkeypatch.setattr(hoard, "learn", lambda tally, keep=(): hoard.listed(script.hoard_list))  # no byte listed against the tally: each is explained in the log
    try:
        go_explore.take_order(explorer, order(0))
        archive = explorer.archive
        measured["rows"], measured["distinct supplies"] = len(archive.places), len({held for held in archive.supplies if held is not None})
        compact = go_explore.compacted(archive, connection, explorer.settings, explorer.emulator)
        measured["compacted"] = per_row({}, breakdown(compact), len(compact.places))
    finally:
        ended(connection)
        monkeypatch.undo()
    print(f"\n{measured['rows']} rows, {measured['distinct supplies']} distinct supplies, {measured['relearned']} hoard lists; bytes per row at the chunk's end:\n"
          f"{table(measured['chunk'])}\nbytes per save once compacted:\n{table(measured['compacted'])}")
    return measured


def test_the_chunk_is_shaped_like_a_real_one(sizes):
    assert sizes["rows"] > 5000 and sizes["distinct supplies"] < sizes["rows"] / 4 and sizes["relearned"] > 3


def test_a_row_costs_the_main_process_little(sizes):
    """Each save's supplies as its own tuple of floats cost ~3.2 KB a row at 100 hoarded bytes, retired rows included."""
    assert sizes["chunk"]["supplies"] < 300, f"{sizes['chunk']['supplies']:.0f} bytes of supplies per row"
    assert sizes["chunk"]["total"] < 2500, f"{sizes['chunk']['total']:.0f} bytes per row"


def test_a_compacted_save_costs_the_main_process_little(sizes):
    assert sizes["compacted"]["total"] < 1500, f"{sizes['compacted']['total']:.0f} bytes per save"
