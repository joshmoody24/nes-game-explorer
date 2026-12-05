"""Archives rebuilt from a run's facts (go_explore.archive_from_facts), from a few hand-made saves."""
import os

import numpy as np

import facts
import go_explore
import states
from emulator import Emulator
from explorers import ROM, Settings

OLD_ROOM, NEW_ROOM = ("scroll", 0, 0, 1, 1), ("scroll", 5, 0, 81, 1)


def run_with_saves(tmp_path, places):
    connection = facts.connect(tmp_path / "facts.sqlite")
    states.use(connection)
    run = facts.new_run(connection, "test")
    with connection:
        for row, place in enumerate(places):
            facts.append(connection, "saves", {"run": [run], "row": [row], "place": [repr(place)], "x": [0], "y": [0],
                                               "generation": [0], "tail": [b"\x00" * (row + 1)],
                                               "supplies": [np.asarray((), "<f8").tobytes()], "look": [7], "found_at_frames": [row]})
            connection.execute("INSERT INTO states VALUES (?, ?, ?)", (run, row, states.pack(bytes(100))))
    return connection, run


def test_a_focused_chunk_knows_the_places_it_left_out(tmp_path):
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, NEW_ROOM])
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    archive = go_explore.archive_from_facts(connection, run, Settings(), emulator, focus_share=0.5)
    assert archive.places == [NEW_ROOM]
    order = dict(archive.room_order)
    assert archive.offer(OLD_ROOM, bytes(100), (), parent=0, look=7) is None
    assert archive.room_order == order
    states.use(None)
