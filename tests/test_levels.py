"""Hits that add up: in a room a dream won in, a place also says how low the dreamt byte is (--count-dreamt)."""
import json

import numpy as np
import pytest

import facts
import go_explore
from explorers import Settings, levels_of, with_level
from places import read, room_of

HERE, ELSEWHERE = ("scroll", 5, 14, 3, 2), ("scroll", 4, 14, 3, 2)


def dream(connection, run, room, *found):
    with connection:
        connection.execute("INSERT INTO dreams (run, chunk, at_frames, room, tried, found, frames) VALUES (?, 0, 0, ?, 1, ?, 1)", (run, json.dumps(room), json.dumps(found)))


def test_only_in_the_dreamt_room_does_a_place_say_how_low_the_byte_is():
    memory, settings = np.arange(256, dtype=np.uint8), Settings(levels="5,14:96")
    assert with_level(HERE, memory, settings) == (*HERE, (96,))
    assert with_level(ELSEWHERE, memory, settings) == ELSEWHERE
    assert with_level(HERE, memory, Settings()) == HERE


def test_a_place_with_a_level_is_in_the_same_room_and_reads_back():
    place = with_level(HERE, np.arange(256, dtype=np.uint8), Settings(levels="5,14:96 5,14:7"))
    assert place[-1] == (96, 7) and room_of(place) == room_of(HERE) and read(str(place)) == place


def test_the_levels_are_what_the_runs_dreams_found(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "test")
    assert levels_of(facts.dreams(connection, run)) == ""
    dream(connection, run, ["room", 5, 14], [1035, [], 7, 60])
    dream(connection, run, ["room", 6, 14], [1035, [], 7, 60])
    dream(connection, run, ["room", 1, -2])
    assert levels_of(facts.dreams(connection, run)) == "5,14:1035 6,14:1035"


def test_not_with_goals_yet():
    with pytest.raises(SystemExit):
        go_explore.parse_arguments(["test", "--count-dreamt", "--goals"])


def live(archive):
    return np.flatnonzero(archive.active.view()).tolist()


def test_a_run_that_dreams_between_chunks_goes_on_and_replays(tmp_path, monkeypatch):
    monkeypatch.setattr(go_explore, "RUNS", tmp_path)
    file = str(tmp_path / "facts.sqlite")

    def chunk(number):
        args, settings = go_explore.parse_arguments(["test", "--facts", file, "--count-dreamt", "--seed", str(number), "--workers", "1", "--segments", "30", "--chunk", str(number), *(["--resume", "1"] if number else [])])
        explorer, run_dir = go_explore.started(args, settings)
        go_explore.explore_chunk(explorer, args, run_dir)
        return explorer.archive

    first, connection = chunk(0), facts.connect(file)
    for room in {room_of(first.places[i]) for i in live(first)}:
        dream(connection, 1, list(room), [106, [], 7, 60])  # her energy: any byte that stands still will do
    levelled = lambda archive: sum(isinstance(archive.places[i][-1], tuple) for i in live(archive))
    second = chunk(1)
    assert levelled(first) == 0 < levelled(second)
    third = chunk(2)  # from the facts, in an archive of its own: resuming checks the live fingerprint against the replay's
    assert levelled(third) > levelled(second)
