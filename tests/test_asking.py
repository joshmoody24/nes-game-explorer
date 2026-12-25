"""The one account of what is asked in throwaway copies (asking.py)."""
import math

import pytest

import asking
import facts


def test_what_was_asked_by_hand_costs_the_run_nothing(monkeypatch, tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "a run")
    monkeypatch.setattr(facts, "_own_frames", lambda *_: 1000)
    ask = lambda table, **row: connection.execute(f"INSERT INTO {table} (run, {', '.join(row)}) VALUES (?, {', '.join('?' * len(row))})", (run, *row.values()))
    ask("questions", chunk=None, frames=999, frames_without=0)
    ask("questions", chunk=1, frames=60, frames_without=10)
    ask("dreams", chunk=2, frames=30)
    assert facts.asked_frames(connection, run) == {"questions": 70, "dreams": 30, "signs": 0} and facts.tries_frames(connection, run) == 900


def played(prices, chunks, a_chunk=100):
    """{table: the frames it had}, and the account at its lowest. prices: {table: what it asks for each time it can}."""
    had, account, lowest = dict.fromkeys(prices, 0), 0, 0
    for _ in range(chunks):
        account += a_chunk / asking.TRIED
        askers = [asking.Asker(table, lambda price=price: price, lambda left, price=price, table=table: [{"frames": price}] * (int(left // price) if table == "dreams" else 1)) for table, price in prices.items()]
        for table, rows in asking.take_turns(askers, dict(had), account):
            had[table] += sum(map(asking.took, rows))
            account -= sum(map(asking.took, rows))
        lowest = min(lowest, account)
    return had, lowest


def test_a_dear_question_is_saved_up_for_and_nothing_is_ever_owed():
    had, lowest = played({"dreams": 10, "questions": 400}, 100)
    assert lowest == 0 and 4500 <= sum(had.values()) <= 5000 and abs(had["dreams"] - had["questions"]) <= 800


@pytest.mark.parametrize("nothing_to_ask", ["dreams", "questions"])
def test_who_has_nothing_to_ask_leaves_all_to_the_other(nothing_to_ask):
    had, _ = played({"dreams": 10, "questions": 40} | {nothing_to_ask: math.inf}, 100)
    assert had.pop(nothing_to_ask) == 0 and sum(had.values()) >= 4000  # one question a chunk
