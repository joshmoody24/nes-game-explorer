"""
Why a trial can't be believed, judged before its rounds: from its file and the pretend games (shared), and from what its two forks told
of their rehearsal (judged; trial_fork.py). Each link once broke unseen and cost hours (the 88 void tests of December).
Nothing here plays or reads a file (trial.py does).
"""
import dataclasses
import math
from typing import NamedTuple

import numpy as np

import verdict
import write_budget

HALF = 0.5  # of the better side's forks must be forecast to pass


@dataclasses.dataclass(frozen=True)
class Link:
    name: str
    ok: bool  # False refuses the trial; None: a doubt, which its verdict carries
    said: str

    def __str__(self):
        return f"{'?' if self.ok is None else 'ok' if self.ok else 'NO':3} {self.name:22} {self.said}"


def hold(links):
    return not any(link.ok is False for link in links)


def verdict_of(links):
    refused, doubts = ([link.name for link in links if link.ok is ok] for ok in (False, None))
    return f"REFUSED: {', '.join(refused)}" if refused else f"READY{', with doubts about ' + ', '.join(doubts) if doubts else ''}"


# --- what both sides have, which this trial can't show the harm of ---

def pairs(both):
    """{option of both sides: the comparisons that can show its harm, [(with it, without it)]}: beside those named before it, and beside
    all the others. Alone isn't enough, as one that helps can hide one that harms (--item-age hid --keep-unmatched)."""
    whole = frozenset(both)
    return {option: [(frozenset(both[:k + 1]), frozenset(both[:k])), (whole, whole - {option})] for k, option in enumerate(both)}


class Earlier(NamedTuple):
    """A trial that began before."""
    trial: object  # trial.Trial
    word: str  # what it came to
    compared: bool  # whether it could see harm
    said: str


def shared(trial, games, unplayed, earlier):
    """games: {set of options: {pretend world: tries to its goal, seed by seed}}; unplayed: the options those can't play;
    earlier: [Earlier], the latest last."""
    links = []
    for option, compared in pairs(trial.shared).items():
        same = [[its for its in earlier if (its.trial.options["with"], its.trial.options["without"]) == pair] for pair in dict.fromkeys(compared)]
        said = [its.said for trials in same for its in trials]
        # The last decides, as it may have been mended since the ones before; but aimed tries can't clear it for ordinary play.
        last = [[its.word for its in trials if its.compared and (its.word == "WORSE" or trial.aimed or not its.trial.aimed)][-1:] for trials in same]
        shown = any(last)
        lost = [world for more, less in compared for world in slower(games[more], games[less])]
        if any(games[more] != games[less] for more, less in compared):
            shown = True
            said.append(f"slower in the pretend games: {', '.join(dict.fromkeys(lost))}" if lost else "nowhere slower in the pretend games")
        harms = bool(lost) or ["WORSE"] in last
        why = "cannot play it" if option in unplayed else "aren't changed by it"
        so_far = "only aimed tries compared it, which can't clear it for ordinary play" if any(its.compared for trials in same for its in trials) else (
            f"nothing compared it beside {' '.join(sorted(compared[0][1])) or 'nothing'}")
        first = f"{so_far}, so its harm would go unseen: the pretend games {why}; a trial of its own first"
        links.append(Link(f"both: {option}", False if harms or not shown else None, "; ".join(said + [first] * (not shown))))
    more, less = trial.options["with"], trial.options["without"]
    if before := [its.said for its in earlier if its.trial.asks == trial.asks]:
        links.append(Link("asked before", None, "; ".join(before)))
    if lost := slower(games[more], games[less]):  # a win there counts for nothing: one rule won there and was dead on the real archive
        links.append(Link("pretend games", None, f"the change is slower in {', '.join(lost)}: why?"))
    return links


def slower(mine, theirs):
    from scipy.stats import mannwhitneyu
    return [f"{world} ({np.median(tries):.0f} tries v {np.median(theirs[world]):.0f})" for world, tries in mine.items()
            if mannwhitneyu(tries, theirs[world], alternative="greater").pvalue < verdict.FALSE_ALARMS / len(mine)]


# --- what the forks told ---

def judged(trial, told):
    """told: {"with": .., "without": ..}, trial_fork.rehearse's answers or {"crashed": .., "log": ..}."""
    if crashed := {side: its for side, its in told.items() if "crashed" in its}:
        return [Link(f"plays: {side}", False, f"ended with {its['crashed']} (its limit is {trial.memory}):\n{its['log']}") for side, its in crashed.items()]
    start = told["without"]["start"]
    same = told["with"]["start"] == start
    return [Link("same start", same, f"{start['live']:,} live saves" if same else f"the sides opened {told['with']['start']} and {start}"),
            Link("start", start["the event"] == start["known past"], f"{start['the event']:,} of its live saves are past the mark, and its case says {start['known past']:,}"),
            Link("group", start["at the spot"] > 0, f"{start['at the spot']:,} of its live saves are at the spot"),
            acts(told), *(win_counts(side, its) for side, its in told.items()), *(memory_lasts(trial, side, its) for side, its in told.items()), reach(trial, told)]


def supplies(told):
    """What each side's judge has proven a supply, for whoever reads it: junk there spoils what "strong" means. It refuses nothing."""
    return "supplies counted: " + "; ".join(f"{side} {', '.join(map(str, its.get('supplies', []))) or 'none'}" for side, its in told.items())


def acts(told):
    differs = next((number for number, (a, b) in enumerate(zip(told["with"]["acts"], told["without"]["acts"]), 1) if a != b), None)
    return Link("the option acts", differs is not None, f"try {differs:,} is the first that differs" if differs else
                f"it did nothing in {len(told['with']['acts']):,} tries: the same saves, buttons and finds")


def win_counts(side, its):
    wins = its["stored wins"]
    missed = [state for state, counted in wins.items() if not counted]
    return Link(f"a win counts: {side}", not missed if wins else None, f"offered as a find, {len(wins) - len(missed)} of {len(wins)} stored wins are kept and counted"
                + f", not {', '.join(missed)}" * bool(missed))


def memory_forecast(samples, frames):
    """(the bytes a fork surely holds at its end, the most it may), from [(frames, bytes)]: a line through the later half, the first being
    the start and its judging. It falls and rises as retired saves are forgotten, so its slope is only known to twice its error.
    None: too few looks."""
    later = [(at, held) for at, held in samples if at >= samples[-1][0] / 2]
    if len({at for at, _ in later}) < 5:
        return None
    (slope, base), spread = np.polyfit(*zip(*later), 1, cov=True)
    left, now, error = frames - later[-1][0], max(held for _, held in samples), 2 * math.sqrt(spread[0, 0])
    return tuple(float(now + max(rises, 0) * left) for rises in (slope - error, slope + error))


def memory_lasts(trial, side, its):
    forecast, limit = memory_forecast(its["memory"], trial.frames), write_budget.bytes_of(trial.memory)
    if forecast is None:
        return Link(f"memory: {side}", False, "too few looks at it to say: a longer rehearsal (minutes)")
    least, most = (held / 2**30 for held in forecast)
    ok = False if forecast[0] > limit else True if forecast[1] <= limit else None
    return Link(f"memory: {side}", ok, f"{least:.2f} to {most:.2f} GB at {trial.frames / 1e6:,.0f}M frames, of {trial.memory}" + f": ask for {math.ceil(most * 1.2)}G" * (not ok))


def wins_a_fork(trial, its):
    """(the least, the most) kept wins a fork may expect in its budget, by what all rehearsals of the trial kept: a 95% range, as if each
    came by itself. Several of one lucky line promise too much."""
    from scipy.stats import chi2
    kept, budgets = its["kept"], trial.frames / its["frames"]
    return budgets * (chi2.ppf(0.025, 2 * kept) / 2 if kept else 0), budgets * chi2.ppf(0.975, 2 * kept + 2) / 2


def minutes_a_fork(trial, told):
    """Of the slower side, where it never passes."""
    return max(trial.frames / its["frames a second"] / 60 for its in told.values())


def reach(trial, told):
    """Whether enough forks of the better side surely pass for a difference to show, and which differences would."""
    chance = {side: tuple(1 - math.exp(-wins) for wins in wins_a_fork(trial, its)) for side, its in told.items()}
    ok = True if max(least for least, _ in chance.values()) >= HALF else None if trial.anyway else False
    said = []
    for side, its in told.items():
        saves = ", ".join(f"{name} {its['start'][name]:,} -> {n:,}" for name, n in its["alive"].items())
        said.append(f"{side}: {its['made']} wins made and {its['kept']} kept in {its['frames'] / 1e6:,.1f}M frames, {its['tries']:,} tries, {its['from the spot']:,} of them "
                    f"from the spot; {chance[side][0]:.0%} to {chance[side][1]:.0%} of forks would pass; saves alive: {saves}")
    if ok is not True:
        said.append(trial.anyway and f"going on anyway: {trial.anyway}" or ("too few wins seen to say: rehearse again, what is kept adds up, or for more minutes"
                    if max(most for _, most in chance.values()) >= HALF else "under half: a longer budget or a nearer start") + ", or say why in anyway")
    return Link("reach", ok, f"\n{'':26}".join([*said, power_forecast(trial, chance["without"])]))


def power_forecast(trial, chances):
    """What its rounds would see, by the least and by the most that forks without the change may pass: one number alone once said 1% where
    the verdict said 98%. Where few pass without it, even 10x is a small gain, so what that comes to is said too."""
    ends, most = {verdict.as_simulated(chance): verdict.would_see(chance, trial.rounds) for chance in chances}, max(verdict.SPEEDS)
    each = "; ".join(f"if {chance:.0%} of forks without the change pass (at {most}x {1 - (1 - chance) ** most:.0%} would), they {verdict.said(sees)}" for chance, sees in ends.items())
    count = {(True,): "would", (False,): "would not"}.get(tuple({clears(sees) for sees in ends.values()}), "may or may not")
    return f"{trial.rounds} rounds: {each}; so CAN'T SAY {count} count as having compared the option"


def clears(sees):
    """Whether a trial that would see (verdict.would_see) this much and finds nothing has shown an option harmless."""
    return sees[verdict.HARM] >= HALF
