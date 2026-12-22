"""checks/door_effort.py on a made-up facts file: a fork's door tries count the snapshot's door-cell saves and the saves
the fork made in their rooms, armed ones apart, and only the named snapshot's labels and forks."""
import pytest

import facts
from checks import door_effort

DOOR_ROOM, ELSEWHERE = "('scroll', 5, 7, 80, 112)", "('scroll', 1, 1, 17, 17)"


def run_with(connection, name, rows, parent=None):
    """A run whose saves are rows: (row, place, missiles, map cell or None for no label)."""
    run = facts.new_run(connection, "made up", name=name, parent_run=parent)
    with connection:
        connection.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 0, 0, '4217')", (run,))
        facts.append(connection, "saves", {"run": [run] * len(rows), "row": [r[0] for r in rows], "place": [r[1] for r in rows],
                                           "supplies": [bytes([r[2]]) for r in rows], "hoarding": [0] * len(rows)})
        facts.create(connection, "labels")
        connection.executemany("INSERT INTO labels (run, row, area, map_y, map_x, game_mode) VALUES (?, ?, ?, ?, ?, 3)",
                               [(run, r[0], *r[3]) for r in rows if r[3]])
    return run


def tried(connection, run, starts):
    with connection:
        facts.append(connection, "tries", {"run": [run] * len(starts), "try": list(range(len(starts))), "start": starts,
                                           "frames_at_end": [20_000_000] * len(starts)})


def test_door_tries_count_the_snapshots_door_saves_and_the_forks_own_in_their_rooms(tmp_path, capsys):
    connection = facts.connect(tmp_path / "facts.sqlite")
    other = run_with(connection, "another run", [(0, ELSEWHERE, 9, door_effort.DOOR)])  # its labels must not leak in
    snapshot = run_with(connection, "bench/q", [(0, ELSEWHERE, 9, (2, 29, 8)), (1, DOOR_ROOM, 0, door_effort.DOOR),
                                                (2, DOOR_ROOM, 5, door_effort.DOOR)])
    fork = run_with(connection, "fork/q/a-s1", [(3, "('record', ('room', 5, 7), 1035, 90)", 6, None), (4, ELSEWHERE, 9, None)], parent=snapshot)
    tried(connection, fork, [0, 0, 1, 2, 2, 3, 3, 3, 4])
    run_with(connection, "fork/q/idle-s1", [], parent=snapshot)  # no tries: left out
    tried(connection, run_with(connection, "fork/other/a-s1", [], parent=other), [0])
    rooms, forks = door_effort.efforts(connection, snapshot)
    assert dict(rooms) == {("room", 5, 7): 2}
    assert [(f["run"], f["tries"], f["door"], f["own"], f["armed"]) for f in forks] == [(fork, 9, 6, 3, 5)]
    with pytest.raises(SystemExit):
        door_effort.efforts(connection, fork)  # not a snapshot with door saves
    door_effort.main([str(tmp_path / "facts.sqlite"), str(snapshot)])
    assert "door tries 6 (3.0 per 10M), of them from its own saves 3 (1.5 per 10M); armed 5 (2.5 per 10M)" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        door_effort.main([str(tmp_path / "facts.sqlite")])  # the snapshot must be named
