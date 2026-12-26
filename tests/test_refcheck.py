import pytest

import refcheck


@pytest.mark.parametrize("more", [(), ("--kill",)])
def test_a_run_that_dreams_plays_as_it_always_did(tmp_path, more):
    """refC. Killed in the middle of a dream too: the chunk is dreamt and played again, and comes to the same."""
    database = refcheck.played("refC", str(tmp_path), *more)
    if more:
        cut_short, again = (tmp_path / "log.txt").read_text().split("DREAM account")[2].split("KILLED")
        assert "resumed " in cut_short and "DREAM room" in again  # it was in the middle of a dream
    assert refcheck.said("refC", database) == refcheck.REFERENCES["refC"][1]
