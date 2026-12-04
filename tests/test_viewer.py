import facts
from viewer import queries


def tiny_facts(path):
    """A run with three saves and three tries, and a fork of it that keeps no saves."""
    connection = facts.connect(path)
    run = facts.new_run(connection, "a test run")
    fork = facts.new_run(connection, "a test fork", parent_run=run)
    facts.append(connection, "saves", {"run": [run] * 3, "row": [0, 1, 2], "x": [0, 40, 41], "y": [0, 0, 0],
                                       "parent": [None, 0, 1], "found_by": [None, 0, 2], "generation": [0, 0, 0]})
    facts.append(connection, "tries", {"run": [run] * 3, "try": [0, 1, 2], "start": [0, 0, 1], "pool": ["map", "records", "depth"],
                                       "chosen_at_frames": [0, 200, 400], "new_places": [1, 0, 1], "died": [0, 1, 0]})
    facts.append(connection, "tries", {"run": [fork], "try": [0], "start": [2], "pool": ["map"]})
    connection.commit()
    return connection, run, fork


def test_summary_replays_tries_and_finds(tmp_path):
    connection, run, _ = tiny_facts(tmp_path / "facts.sqlite")
    summary = queries.summary(connection, run)
    assert summary["try_cell"] == [0, 0, 1]  # saves 1 and 2 share the 16 px cell at x 32-47
    assert [summary["pools"][p] for p in summary["try_pool"]] == ["map", "records", "depth"]
    assert summary["try_died"] == [0, 1, 0]
    assert sorted(zip(summary["growth"]["cell"], summary["growth"]["bucket"], summary["growth"]["saves"])) == [(0, 0, 1), (1, 0, 1), (1, 2, 1)]


def test_a_fork_is_drawn_on_its_parents_saves(tmp_path):
    connection, run, fork = tiny_facts(tmp_path / "facts.sqlite")
    summary = queries.summary(connection, fork)
    assert summary["saves_run"] == run and summary["try_cell"] == [1]


def test_a_save_lists_its_tries_and_what_each_found(tmp_path):
    connection, run, _ = tiny_facts(tmp_path / "facts.sqlite")
    save = queries.save(connection, run, 0)
    assert [(t["try"], t["children"]) for t in save["tries_from"]] == [(0, 1), (1, 0)]
    assert save["deaths"] == 1 and save["children"] == 1
