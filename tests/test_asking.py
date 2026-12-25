"""The one account of what is asked in throwaway copies (asking.py)."""
from types import SimpleNamespace

import pytest

import asking
import edges
import facts


def test_dreams_and_questions_are_paid_from_one_account_that_opens_with_the_first(monkeypatch, tmp_path):
    connection, played = facts.connect(tmp_path / "facts.sqlite"), []
    run = facts.new_run(connection, "a run")
    monkeypatch.setattr(facts, "_own_frames", lambda *_: played[-1])
    def after(frames):
        played.append(frames)
        return asking.account(connection, run)
    ask = lambda table, **row: connection.execute(f"INSERT INTO {table} (run, {', '.join(row)}) VALUES (?, {', '.join('?' * len(row))})", (run, *row.values()))
    assert after(10_000) == 0
    ask("questions", chunk=None, at_frames=5000, frames=999, frames_without=0)  # told by hand
    for frames in 60, 20:  # one asking's two rows
        ask("questions", chunk=1, at_frames=10_100, frames=frames, frames_without=10)
    assert after(10_100) == -100 and after(10_300) == 0
    ask("dreams", chunk=2, at_frames=10_330, frames=30)
    assert after(10_330) == -30 and after(10_430) == 20


@pytest.mark.parametrize("left, rooms, asks", [(0, 1, True), (-1, 1, False), (0, 0, False)])
def test_nobody_asks_before_the_last_asking_is_paid(monkeypatch, left, rooms, asks):
    monkeypatch.setattr(edges, "to_ask", lambda *_: range(rooms))
    monkeypatch.setattr(edges, "ask", lambda *_: ["a row"])
    archive = SimpleNamespace(steps=SimpleNamespace(stood_in=(), is_the_rooms=None))
    assert asking.take_turn(archive, None, [], left, map, lambda line: None) == ["a row"] * asks
