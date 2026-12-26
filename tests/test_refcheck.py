import pytest

import refcheck


@pytest.mark.parametrize("kill", [False, True])
def test_a_run_that_dreams_plays_as_it_always_did(tmp_path, kill):
    """refC. Killed in the middle of a dream too: the chunk is dreamt and played again, and comes to the same."""
    came = refcheck.little_game(tmp_path, kill)
    if kill:
        cut_short, again = came["log"].split("DREAM account")[2].split("KILLED")
        assert "resumed " in cut_short and "DREAM room" in again  # it was in the middle of a dream
    assert refcheck.said("refC", came["facts"]) == refcheck.REFERENCES["refC"][1]
