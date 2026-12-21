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
