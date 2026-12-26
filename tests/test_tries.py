"""The core in Rust plays a run's tries as Python does (checks/tries_beside.py), and a try that isn't the same is caught."""
import pytest

from checks import tries_beside
from explorers import Segment
from tiny import play


@pytest.mark.slow
@pytest.mark.parametrize("flags", [(), ("--odd-tries", "--proven-health", "--item-age")], ids=["plain", "with the ways of the power-on runs"])
def test_rust_plays_the_little_games_tries_as_python(tmp_path, monkeypatch, flags):
    monkeypatch.setenv("EXPLORER_WORKER", "checks.tries_beside")
    monkeypatch.setenv("TRIES_TOLD", str(tmp_path / "told"))
    play.play(tmp_path / "run", most=3e5, chunk=1.5e5, workers=1, flags=flags)
    assert '"same": 100' in (tmp_path / "told").read_text()


def test_a_difference_names_its_field_and_step():
    one = dict(start=0, candidates=[((("scroll", 0, 0, 1, 1), 0), (b"a", 3, (1.0,), (0, 0), 5))], frames=8, gaps=[1], actions=b"abc")
    other = one | {"actions": b"abd", "candidates": [((("scroll", 0, 0, 1, 1), 0), (b"b", 3, (1.0,), (0, 0), 5))]}
    assert tries_beside.differences(Segment(**one), Segment(**one)) == []
    assert [told.split(":")[0] for told in tries_beside.differences(Segment(**one), Segment(**other))] == ["candidates", "actions"]
    assert "step 2" in tries_beside.differences(Segment(**one), Segment(**other))[1]


@pytest.mark.parametrize("said, ways, asked", [
    ([("button", 7), ("random", .1), ("random", .2), ("random", .3)], 0, [.1, .2, 7, .3]),
    ([("button", 7), ("random", .1), ("random", .2), ("way", 1), ("random", .3)], 2, [.1, .2, 1, 7, .3]),
    ([("button", 7), ("random", .1), ("random", .2), ("way", 2), ("button", 9), ("random", .3)], 2, [.1, .2, 2, 9, .3]),
    ([("button", 7), ("random", .1), ("random", .2), ("way", 3), ("button", 9), ("random", .3)], 2, [.1, .2, 3, 9])])
def test_draws_are_handed_over_as_rust_asks(said, ways, asked):
    recorder = tries_beside.Recorder(None)
    recorder.said = said
    assert recorder.as_rust_asks(ways) == asked
