"""The one account of what is asked in throwaway copies (asking.py)."""
import asking
import edges
import facts


def test_dreams_and_questions_are_paid_from_one_account(monkeypatch, tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "a run")
    monkeypatch.setattr(facts, "_own_frames", lambda *_: 1000)
    assert asking.account(connection, run) == 500
    ask = lambda table, chunk, **frames: connection.execute(f"INSERT INTO {table} (run, chunk, {', '.join(frames)}) VALUES (?, ?, {', '.join('?' * len(frames))})", (run, chunk, *frames.values()))
    ask("questions", None, frames=999, frames_without=0)  # told by hand
    ask("questions", 1, frames=60, frames_without=40)
    assert asking.account(connection, run) == 900 / 2 - 100
    ask("dreams", 2, frames=300)
    assert asking.account(connection, run) == 600 / 2 - 400


def test_nobody_asks_before_the_account_pays_for_it(monkeypatch):
    monkeypatch.setattr(asking, "price", lambda *_: 100)
    monkeypatch.setattr(edges, "ask", lambda *_: ["a row"])
    archive = type("Archive", (), {"steps": type("Steps", (), {"stood_in": (), "is_the_rooms": None})})
    turn = lambda left: asking.take_turn(archive, None, [], left, map, lambda line: None)
    assert turn(99) == [] and turn(100) == ["a row"]
