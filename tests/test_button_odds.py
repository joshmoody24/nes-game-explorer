import numpy as np

from button_odds import ACTIONS, ButtonOdds

START = ACTIONS - 1


def test_start_is_learned_up_where_only_it_pays_and_down_where_it_never_does():
    odds, rng = ButtonOdds(), np.random.default_rng(0)
    for _ in range(300):
        for area, pays in (("title", lambda p: p[START] > 0), ("play", lambda p: True)):
            weights = np.exp(odds.draw(area, rng))
            presses = rng.multinomial(50, weights / weights.sum())
            finds = int(pays(presses)) * (0 if area == "play" and presses[START] else 1)
            odds.credit(area, presses, finds)
    assert odds.report("title")[0][0] == START
    assert odds.report("play")[-1][0] == START


def test_an_action_never_pressed_keeps_the_prior():
    odds = ButtonOdds()
    odds.credit("a", np.eye(ACTIONS)[0] * 1000, 0)
    assert odds.report("a")[0][1] == 1.0 and odds.report("a")[-1][0] == 0


def test_from_facts_reads_each_try_s_own_run_first_and_only_the_source_s_tries_before_the_fork(tmp_path):
    import facts
    from button_odds import from_facts, presses_blob
    connection = facts.connect(tmp_path / "f.sqlite")
    here, there = repr(("scroll", 1, 1, 0, 0)), repr(("scroll", 9, 9, 0, 0))
    # run 2 forked when run 1 had rows 0-1; run 1 went on to row 2, the row run 2 gave its own first save
    saves = [(1, 0, there, 0), (1, 1, there, 10), (2, 2, here, 5), (1, 2, there, 50)]
    connection.executemany("INSERT INTO saves (run, row, place, found_at_frames) VALUES (?, ?, ?, ?)", saves)
    press = presses_blob(np.eye(ACTIONS)[0])
    tries = [(1, 0, 1, press), (1, 0, 99, press), (2, 2, 0, press), (2, 0, 0, press)]  # source try at 99: after the fork
    connection.executemany("INSERT INTO tries (run, start, chosen_at_frames, presses, new_places) VALUES (?, ?, ?, ?, 0)", tries)
    odds = from_facts(connection, [1, 2])
    assert odds.presses[("room", 1, 1)][0] == 1  # run 2's own save at row 2, not run 1's
    assert odds.presses[("room", 9, 9)][0] == 2  # run 1's try at 1 and run 2's adopted start, not the try at 99
