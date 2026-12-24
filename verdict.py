"""
What the rounds of a trial show, and when enough are played. A round is one fork with the change beside one without it. After each
round from the FIRST on the two sides are compared by a log-rank z: who passed in fewer frames, a fork that never passed counting for
its whole budget. Two equal sides cross the bar at any look in 1 trial of 20 at most. Looking after every round ends most trials sooner,
and costs some power beside one look at the end: would_see says how much is left.
Nothing here plays or reads a file (trial.py does).

A side's passes are the frames each of its forks took, round by round, math.inf where it never passed.
"""
import functools
import math

import numpy as np

FIRST = 4  # rounds: before that even 4 v 0 is luck
FALSE_ALARMS = 0.05
SIMULATED = 20_000  # trials, to find the bar
CHANCES = (.1, .3, .6, .9, .99)  # that a fork passes in its budget: the bar must hold at each
LOSSES_AT_MOST = 2  # times forks were lost, before a trial is void
SIDES = "with", "without"
HARM = 1 / 3  # times as fast: the harm a trial must be able to see, to count as having compared an option
SPEEDS = (10, 5, 3, 2, 1 / 2, HARM)  # times as fast, for which a trial says how often it would see it


def looks(with_it, without):
    """The z at every look from the FIRST, (trials, looks), of the passes of many trials at once, (trials, rounds): above 0 the change is ahead."""
    return np.stack([z(with_it[:, :k], without[:, :k]) for k in range(FIRST, with_it.shape[1] + 1)], 1)


def z(with_it, without):
    """Forks that pass at the very same frame go in the order they are listed, so half of each order: all alike gives 0."""
    return (listed_z(with_it, without) - listed_z(without, with_it)) / 2


def listed_z(with_it, without):
    times = np.concatenate([with_it, without], 1)
    order = np.argsort(times, axis=1, kind="stable")  # who never passed is last, so everybody behind a pass was still playing then
    passed, its = np.isfinite(np.take_along_axis(times, order, 1)), order < with_it.shape[1]
    share = np.cumsum(its[:, ::-1], 1)[:, ::-1] / np.arange(times.shape[1], 0, -1)  # of those still playing at each pass, the change's
    ahead, spread = (passed * (its - share)).sum(1), (passed * share * (1 - share)).sum(1)
    return ahead / np.sqrt(np.where(spread > 0, spread, np.inf))


def simulated(chance, times_as_fast, rounds, trials, seed=1):
    """looks at trials whose forks pass at an even rate: without the change with this chance, with it that many times as fast."""
    rng, rate = np.random.default_rng(seed), -math.log(1 - chance)
    with_it, without = rng.exponential(1 / (rate * times_as_fast), (trials, rounds)), rng.exponential(1 / rate, (trials, rounds))
    return looks(*(np.where(times < 1, times, np.inf) for times in (with_it, without)))


@functools.cache
def bar(rounds):
    """The z that settles a trial of at most this many rounds."""
    return max(seldom_reached(np.abs(simulated(chance, 1, rounds, SIMULATED)).max(1)) for chance in CHANCES)


def seldom_reached(values):
    """The least of them that at most FALSE_ALARMS of them reach. Few rounds give few different z, so a quantile's own value may be a step that more reach."""
    ordered = np.sort(values.round(9))
    steps = np.append(np.unique(ordered), np.inf)
    return float(steps[1 - np.searchsorted(ordered, steps) / len(ordered) <= FALSE_ALARMS][0]) - 1e-9  # what the rounding took


def as_simulated(chance):
    """0 and 1 have no rate."""
    return min(max(chance, .02), .98)


def would_see(chance, rounds):
    """{times as fast: how often a change of that size is called what it is}, where forks without it pass with this chance."""
    def called(speed):
        ahead = simulated(as_simulated(chance), speed, rounds, SIMULATED // 10) * (1 if speed > 1 else -1)
        return float((ahead >= bar(rounds)).any(1).mean())
    return {speed: called(speed) for speed in SPEEDS}


def said(seen):
    """would_see in words."""
    faster, slower = (", ".join(f"{max(speed, 1 / speed):.0f}x {share:.0%}" for speed, share in seen.items() if (speed > 1) == up) for up in (True, False))
    return f"would see a change that is faster {faster} of the time; slower {slower}"


def settled(with_it, without, rounds):
    """("BETTER", "WORSE" or None, the rounds it took, its z) at the first look where the bar was crossed; later rounds don't count."""
    if len(with_it) < FIRST:
        return None, len(with_it), 0.0
    seen = looks(np.array([with_it]), np.array([without]))[0]
    crossed = np.flatnonzero(np.abs(seen) >= bar(rounds))
    look = crossed[0] if len(crossed) else len(seen) - 1
    return ("BETTER" if seen[look] > 0 else "WORSE") if len(crossed) else None, FIRST + int(look), float(seen[look])


def over(with_it, without, rounds):
    """Why no more rounds are played, or None."""
    if settled(with_it, without, rounds)[0]:
        return "the bar is crossed"
    left = rounds - len(with_it)
    if left <= 0:
        return "every round is played"
    at_once, never = [k / left for k in range(left)], [math.inf] * left  # the best that can still come, for either side
    if any(settled(with_it + mine, without + theirs, rounds)[0] for mine, theirs in ((at_once, never), (never, at_once))):
        return None
    return "nothing that can still come would cross the bar"


# --- the log of a trial's forks: {"begun": [[round, side], ...]} before they are launched, then a line of each as it ends,
# {round, side, passed (frames, or None), frames, seconds, ...} or {round, side, crashed, log}, or {"called off": why} for all of them ---

def ends(lines):
    """The forks that ended whole, {(round, side): its line}."""
    return {(line["round"], line["side"]): line for line in lines if "passed" in line}


def lacking(trial, lines):
    done = ends(lines)
    return [(n, side) for n in range(1, trial.rounds + 1) for side in SIDES if (n, side) not in done]


def losses(lines):
    """What was lost: each fork that crashed, and each time the trial itself broke off while forks played. Forks lost are played again,
    and the slow ones are lost first, so a few losses are all a verdict can bear. Those called off before they played (no room for
    one, another start) are none."""
    lost, playing = [], []
    for line in [*lines, {"begun": []}]:
        if "begun" in line:
            lost += [f"broke off with {', '.join(f'{side}-{n}' for n, side in playing)} playing"] * bool(playing)
            playing = line["begun"]
        elif "called off" in line:
            playing = []
        else:
            playing = [fork for fork in playing if fork != [line["round"], line["side"]]]
            if "crashed" in line:
                lost.append(f"{line['side']}-{line['round']} crashed ({line['crashed']}): {line['log'][-300:]}")
    return lost


def passes_of(trial, lines):
    """{side: its passes} of the rounds both sides ended, up to the first that lacks a fork."""
    done, whole = ends(lines), min((n for n, _ in lacking(trial, lines)), default=trial.rounds + 1)
    return {side: [done[n, side]["passed"] or math.inf for n in range(1, whole)] for side in SIDES}


def why_over(trial, lines):
    if len(losses(lines)) >= LOSSES_AT_MOST:
        return f"forks were lost {len(losses(lines))} times"
    return over(*passes_of(trial, lines).values(), trial.rounds)


def power(trial, lines):
    """would_see, by how often the forks without the change passed."""
    without = passes_of(trial, lines)["without"]
    return would_see(np.isfinite(without).mean() if without else 0, trial.rounds)


def judged(trial, lines, ended):
    """(BETTER, WORSE, CAN'T SAY or VOID; that with what it rests on and what it doesn't show)."""
    passes, lost = passes_of(trial, lines), losses(lines)
    called, rounds, its_z = settled(*passes.values(), trial.rounds)
    word = "VOID" if len(lost) >= LOSSES_AT_MOST else called or "CAN'T SAY"
    told = [trial.question, f"{word}: {trial.change} at {trial.event}, after {rounds} rounds ({ended}); z {its_z:.2f}, the bar is {bar(trial.rounds):.2f}"]
    for side, its in passes.items():
        speeds = [line["frames"] / line["seconds"] for (_, played), line in ends(lines).items() if played == side]
        at = ", ".join("never" if frames == math.inf else f"{frames / 1e6:,.1f}" for frames in sorted(its[:rounds]))
        told.append(f"  {side:7} passed in {np.isfinite(its[:rounds]).sum()} of {rounds} forks, at {at or '-'} M frames; "
                    f"{np.median(speeds or [0]) / 1000:,.0f}K frames a second")
    told += [f"  lost: {what}" for what in lost]
    unseen = [f"how it does from another start than {trial.start}, or at another spot", "play by the clock, as it is scored by frames"]
    unseen += ["what it is worth in the crowd, as every try was aimed: it can stop a broken part, never adopt or drop an idea"] * trial.aimed
    unseen += ["harm of what both sides have"] * bool(trial.both)
    told += [f"It {said(power(trial, lines))}", f"It doesn't show {'; '.join(unseen)}"]
    return word, "\n".join(told)
