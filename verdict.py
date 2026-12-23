"""
What the forks of a trial show, and when enough have been played. One fork of each arm is a round; after each round from the FIRST on
the arms are compared by a log-rank z: which got to the event in fewer frames, those that never did counting for the frames they
played. BETTER or WORSE needs a z that two equal arms cross at any look in 1 trial of 20 at most, so looking often costs nothing.
Nothing here plays or reads a file (trial.py does).

A fork is a line: {"round", "start", "arm", "first": [when each step was kept first: {"frames", "seconds", ...} or None], "frames",
"seconds"}, or {"round", "start", "arm", "crashed": status}.
"""
import functools
import itertools
import math

import numpy as np

FIRST = 4  # rounds: before that even 4 v 0 is luck
FALSE_ALARMS = 0.05
SIMULATED = 20_000  # trials, to find the bar
CHANCES = (.1, .3, .6, .9, .99)  # that an arm passes in its budget: the bar must hold at each


def z(a, b, at, bt):
    """Of many trials at once, arm a against b: how far a is ahead of even, and the spread luck gives that. Times are (trials, forks), at
    and bt whether each got there."""
    times, there = np.concatenate([a, b], 1), np.concatenate([at, bt], 1)
    of_a = np.zeros(times.shape, bool)
    of_a[:, :a.shape[1]] = True
    order = np.lexsort((~there, times), axis=1)
    times, there, of_a = (np.take_along_axis(its, order, 1) for its in (times, there, of_a))
    waiting = times.shape[1] - np.arange(times.shape[1])
    share = np.cumsum(of_a[:, ::-1], 1)[:, ::-1] / waiting  # of those still on the way, a's
    begins = np.concatenate([np.ones((len(times), 1), bool), times[:, 1:] != times[:, :-1]], 1)  # forks there at the same time see the same others waiting
    share = np.take_along_axis(share, np.maximum.accumulate(begins * np.arange(times.shape[1]), 1), 1)
    spread = (there * share * (1 - share)).sum(1)
    return (there * (of_a - share)).sum(1), spread


def scaled(ahead, spread):
    return np.where(spread > 0, ahead / np.sqrt(np.where(spread > 0, spread, 1)), 0)


def simulated(chance, times_as_fast, rounds, trials, seed=1):
    """z at every look, (trials, looks), of arms that pass at an even rate: b with this chance in its budget, a that many times as fast."""
    rng, rate = np.random.default_rng(seed), -math.log(1 - chance)
    a, b = rng.exponential(1 / (rate * times_as_fast), (trials, rounds)), rng.exponential(1 / rate, (trials, rounds))
    looks = (z(np.minimum(a[:, :k], 1), np.minimum(b[:, :k], 1), a[:, :k] < 1, b[:, :k] < 1) for k in range(FIRST, rounds + 1))
    return np.stack([scaled(*look) for look in looks], 1)


@functools.cache
def bar(rounds, arms=2):
    """The z that calls a winner: equal arms cross it at no look in 19 trials of 20, however many arms meet the control."""
    alarms = FALSE_ALARMS / (arms - 1)
    return max(float(np.quantile(np.abs(simulated(chance, 1, rounds, SIMULATED)).max(1), 1 - alarms)) for chance in CHANCES)


def found(chance, times_as_fast, rounds, arms=2):
    """How often a change this many times as fast is called better, where the control passes with this chance."""
    return float((simulated(min(max(chance, 0.02), 0.98), times_as_fast, rounds, SIMULATED // 10) >= bar(rounds, arms)).any(1).mean())


def compared(forks, arm, control, step, score):
    """The z of arm against control in getting to a step (its number from 0, or -1: the event), start by start and added up."""
    ahead = spread = 0
    for start in {fork["start"] for fork in forks}:
        def of(name):
            its = [fork for fork in forks if (fork["start"], fork["arm"]) == (start, name)]
            there = [fork["first"][step] for fork in its]
            return np.array([[first[score] if first else fork[score] for first, fork in zip(there, its)]], float), np.array([[bool(first) for first in there]])
        (a, at), (b, bt) = of(arm), of(control)
        if a.size and b.size:
            more, wider = z(a, b, at, bt)
            ahead, spread = ahead + more[0], spread + wider[0]
    return float(scaled(np.float64(ahead), np.float64(spread)))


def whole_rounds(trial, forks):
    """The rounds every arm has ended, up to the first that still plays, and their forks: rounds that end soon are those that passed soon,
    so they wait their turn."""
    whole = {n for n in {fork["round"] for fork in forks} if {fork["arm"] for fork in forks if fork["round"] == n} == set(trial.arms)}
    ended = list(itertools.takewhile(whole.__contains__, itertools.count(1)))
    return ended, [fork for fork in forks if fork["round"] in ended]


UNIT = {"frames": "frames", "clock": "seconds"}


def settled(trial, forks):
    """{arm: (BETTER, WORSE or None, its z)} at the first look where any arm crossed the bar, and how many rounds that took. Rounds
    played beyond it, as they had begun, don't count."""
    ended, _ = whole_rounds(trial, forks)
    height, now = bar(trial.rounds, len(trial.arms)), {}
    for look in range(FIRST, min(len(ended), trial.rounds) + 1):
        seen = [fork for fork in forks if fork["round"] in ended[:look]]
        now = {arm: compared(seen, arm, trial.control, -1, UNIT[trial.score]) for arm in trial.arms if arm != trial.control}
        if any(abs(value) >= height for value in now.values()):
            return {arm: ("BETTER" if value >= height else "WORSE" if value <= -height else None, value) for arm, value in now.items()}, look
    return {arm: (None, value) for arm, value in now.items()}, len(ended)


def can_still_win(trial, forks):
    """Whether any arm would cross the bar if it passed at once in every round left, and the control never."""
    ended, seen = whole_rounds(trial, forks)
    if not seen:
        return True
    last, steps = seen[-1], len(seen[-1]["first"])
    left = [{"round": -n, "start": last["start"], "frames": trial.frames, "seconds": max(fork["seconds"] for fork in seen)} for n in range(trial.rounds - len(ended))]
    def best(arm):
        won = [fork | {"arm": arm, "first": [{"frames": k / len(left), "seconds": k / len(left)}] * steps} for k, fork in enumerate(left)] + [fork | {"arm": trial.control, "first": [None] * steps} for fork in left]
        return compared(seen + won, arm, trial.control, -1, UNIT[trial.score])
    return any(best(arm) >= bar(trial.rounds, len(trial.arms)) for arm in trial.arms if arm != trial.control)


def over(trial, forks):
    """Why no more rounds are played, or None."""
    ended, seen = whole_rounds(trial, [fork for fork in forks if "crashed" not in fork])
    if crashed := [fork for fork in forks if "crashed" in fork]:
        return f"{crashed[0]['arm']}'s fork in round {crashed[0]['round']} crashed ({crashed[0]['crashed']})"
    if any(called for called, _ in settled(trial, seen)[0].values()):
        return "an arm crossed the bar"
    if len(ended) >= trial.rounds:
        return "every round is played"
    return None if can_still_win(trial, seen) else "no arm can win any more"


def judged(trial, forks):
    """The verdict in lines: what it is, the forks behind it, and what it doesn't show."""
    if crashed := [fork for fork in forks if "crashed" in fork]:
        return [f"VOID: {len(crashed)} of {len(forks)} forks crashed ({', '.join(sorted({fork['arm'] for fork in crashed}))}); arms that lose forks can't be compared"]
    called, rounds = settled(trial, forks)
    height, control = bar(trial.rounds, len(trial.arms)), trial.control
    counted = [fork for fork in whole_rounds(trial, forks)[1] if fork["round"] in whole_rounds(trial, forks)[0][:rounds]]
    if not counted:
        return ["CAN'T SAY: no round is whole yet"]
    of = lambda arm: [fork for fork in counted if fork["arm"] == arm]
    passed = lambda arm: sum(bool(fork["first"][-1]) for fork in of(arm))
    lines = []
    for arm in trial.arms:
        if arm == control:
            continue
        word, value = called.get(arm, (None, 0))
        steps = [compared(counted, arm, control, k, UNIT[trial.score]) for k in range(len(counted[0]["first"]) - 1)]
        leads = [k for k, its in enumerate(steps) if its >= height]
        lines.append(f"{word or ('LEAD' if leads else CANT_SAY)}: {arm} against {control}: {passed(arm)} v {passed(control)} of {rounds} passed; z {value:.2f}, the bar is {height:.2f}"
                     + (f"; steps on the way, z {', '.join(f'{its:.2f}' for its in steps)}" if steps else ""))
    for arm in trial.arms:
        times = sorted(fork["first"][-1]["frames"] / 1e6 if fork["first"][-1] else math.inf for fork in of(arm))
        lines.append(f"  {arm}: passes at {', '.join('never' if t == math.inf else f'{t:,.1f}' for t in times)} M frames; {np.mean([fork['frames'] / fork['seconds'] for fork in of(arm)]) / 1000:,.0f}K frames a second")
    chance = passed(control) / rounds
    could = {speed: found(chance, speed, trial.rounds, len(trial.arms)) for speed in (2, 3, 5, 10)}
    lines.append(f"It could have seen: {', '.join(f'{speed}x as fast {share:.0%} of the time' for speed, share in could.items())} (asked for: {trial.least})")
    return lines + ["It doesn't show: " + "; ".join(not_shown(trial))]


CANT_SAY = "CAN'T SAY"


def not_shown(trial):
    """What no result of this trial can say, from its file."""
    said = ["whether it helps elsewhere: one spot" if trial.kind == "part" else "which part of the change did it"]
    said += ["another history: one start"] if len(set(trial.starts)) == 1 else []
    said += ["how often such tries come in an ordinary run: every try was aimed"] if trial.aimed else []
    said += [f"anything on the clock's side: scored by {UNIT[trial.score]}"] if trial.score == "frames" else []
    return said + ([f"it was played though the forecast said too few would pass: {trial.anyway}"] if trial.anyway else [])
