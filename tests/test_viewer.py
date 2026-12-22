import sqlite3

import numpy as np

import facts
import states
from viewer import pictures, queries, server


def tiny_facts(path):
    """A run with three saves and three tries, and a fork resumed from it with one save of its own (row 3, after the
    run's rows) and two tries."""
    connection = facts.connect(path)
    run = facts.new_run(connection, "a test run")
    fork = facts.new_run(connection, "a test fork", parent_run=run, start_kind="run", settings={"stop_new_rooms": 5})
    # x, y is the camera; the player is found from player_x/y, else the place's 16 px cell, else the screen's middle.
    facts.append(connection, "saves", {"run": [run] * 3, "row": [0, 1, 2], "x": [-128, 0, -88], "y": [-120, 0, -120],
                                       "place": ["('scroll', 0, 0, 0, 0)", "('scroll', 0, 0, 9, 9)", "('record', ('room', 0, 0), 5, 1)"],
                                       "player_x": [None, 40, None], "player_y": [None, 0, None],
                                       "parent": [None, 0, 1], "found_by": [None, 0, 2]})
    facts.append(connection, "tries", {"run": [run] * 3, "try": [0, 1, 2], "start": [0, 0, 1],
                                       "chosen_at_frames": [0, 200, 400], "new_places": [1, 0, 1], "died": [0, 1, 0]})
    facts.append(connection, "saves", {"run": [fork], "row": [3], "x": [0], "y": [0], "player_x": [100], "player_y": [0], "parent": [2],
                                       "found_by": [0]})
    facts.append(connection, "tries", {"run": [fork] * 2, "try": [0, 1], "start": [2, 3]})
    connection.commit()
    queries.unpacked(connection, fork)
    return connection, run, fork


def test_summary_replays_tries_and_finds(tmp_path):
    connection, run, _ = tiny_facts(tmp_path / "facts.sqlite")
    summary = queries.summary(connection, run)
    assert summary["try_cell"].tolist() == [0, 0, 1]  # saves 1 and 2 share the 16 px cell at x 32-47
    assert list(zip(summary["cells"]["x"], summary["cells"]["y"])) == [(0, 0), (2, 0)]
    assert summary["try_died"].tolist() == [0, 1, 0]
    assert sorted(zip(summary["growth"]["cell"], summary["growth"]["bucket"], summary["growth"]["saves"])) == [(0, 0, 1), (1, 0, 1), (1, 2, 1)]


def test_a_fork_is_drawn_with_its_own_saves_over_its_sources(tmp_path):
    connection, run, fork = tiny_facts(tmp_path / "facts.sqlite")
    summary = queries.summary(connection, fork)
    assert summary["source_run"] == run and summary["tiles_run"] == run
    cells = list(zip(summary["cells"]["x"], summary["cells"]["y"]))
    assert [cells[c] for c in summary["try_cell"].tolist()] == [(2, 0), (6, 0)]  # its second try starts from its own save
    assert queries.save(connection, fork, 2)["tries_from"][0]["children"] == 1


def test_a_save_lists_its_tries_and_what_each_found(tmp_path):
    connection, run, _ = tiny_facts(tmp_path / "facts.sqlite")
    save = queries.save(connection, run, 0)
    assert [(t["try"], t["children"]) for t in save["tries_from"]] == [(0, 1), (1, 0)]
    assert save["deaths"] == 1 and save["children"] == 1


def test_the_reference_map_is_fitted_to_the_main_copy_and_names_the_others(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "a test run")
    rooms = [(mx, my) for mx in range(5) for my in range(4)]
    # Each room's save in the middle of its screen; a second copy of three rooms drawn 19 rooms left and 1 down.
    places = [(mx * 256 + 1000, my * 240 - 500, mx, my) for mx, my in rooms] + [((mx - 19) * 256 + 1000, (my + 1) * 240 - 500, mx, my) for mx, my in rooms[:3]]
    facts.append(connection, "saves", {"run": [run] * len(places), "row": list(range(len(places))), "x": [0] * len(places), "y": [0] * len(places),
                                       "player_x": [p[0] for p in places], "player_y": [p[1] for p in places]})
    facts.append(connection, "labels", {"run": [run] * len(places), "row": list(range(len(places))),
                                        "map_x": [p[2] for p in places], "map_y": [p[3] for p in places]})
    connection.commit()
    fit = queries.reference_fit(connection, run)
    assert (round(fit["room_w"]), round(fit["room_h"]), round(fit["left"]), round(fit["top"])) == (256, 240, 1000 - 128, -500 - 120)
    assert [(c["rooms_x"], c["rooms_y"]) for c in fit["other_copies"]] == [(-19, 1)]


def test_looking_at_a_save_leaves_an_old_file_as_it_was(tmp_path, monkeypatch):
    """Reading a state's dictionary opened the facts to write, which added today's tables to them."""
    monkeypatch.setattr(states, "TRAIN_ON", 20)
    monkeypatch.setattr(states, "DICTIONARY_BYTES", 4000)
    monkeypatch.setattr(facts, "DATABASE", tmp_path / "facts.sqlite")
    rng = np.random.default_rng(0)
    parts = rng.integers(0, 256, (10, 50), np.uint8)
    raws = [b"".join(parts[k].tobytes() for k in rng.integers(0, 10, 40)) for _ in range(30)]
    connection = facts.connect(facts.DATABASE)
    states.use(connection)
    packer = states._Packer()
    with connection:
        connection.executemany("INSERT INTO states VALUES (1, ?, ?)", [(row, packer.pack(raw)) for row, raw in enumerate(raws)])
    connection.execute("DROP TABLE blocks")
    connection.close()
    schema = lambda: sqlite3.connect(facts.DATABASE).execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall()
    before = schema()
    states.use(None)
    monkeypatch.setattr(states, "_decompressors", states._Decompressors())
    server.begin(tmp_path / "pictures")
    assert pictures.state_of(server.connect(), 1, 29) == raws[29]
    assert schema() == before
    states.use(None)
