"""
Why a trial can't be believed, judged before its rounds: from its file and the pretend games (shared), and from what its two forks told
of their rehearsal (judged; trial_fork.py). Each link once broke unseen and cost hours (the 88 void tests of December).
Nothing here plays or reads a file (trial.py does).
"""
import dataclasses
import math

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


def shared(trial, games, unplayed, verdicts):
    """games: {set of options: {pretend world: tries to its goal, seed by seed}}; unplayed: the options those can't play;
    verdicts: {(with, without): what trials said of just these}."""
    links = []
    for option, compared in pairs(trial.shared).items():
        said = [said for pair in dict.fromkeys(compared) for said in verdicts.get(pair, [])]
        lost = [world for more, less in compared for world in slower(games[more], games[less])]
        if any(games[more] != games[less] for more, less in compared):
            said.append(f"slower in the pretend games: {', '.join(dict.fromkeys(lost))}" if lost else "nowhere slower in the pretend games")
        harms = bool(lost) or any(word.startswith("WORSE") for word in said)
        why = "cannot play it" if option in unplayed else "aren't changed by it"
        first = f"nothing compared it beside {' '.join(sorted(compared[0][1])) or 'nothing'}, so its harm would go unseen: the pretend games {why}; a trial of its own first"
        links.append(Link(f"both: {option}", False if harms or not said else None, "; ".join(said) or first))
    more, less = trial.options["with"], trial.options["without"]
    if before := verdicts.get((more, less)):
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
            Link("start", not start["the event"], f"{start['the event']:,} of its live saves are past the mark"),
            Link("group", start["at the spot"] > 0, f"{start['at the spot']:,} of its live saves are at the spot"),
            Link("supplies", True, "; ".join(f"{side} counts {', '.join(map(str, its['supplies'])) or 'none'}" for side, its in told.items())),
            acts(told), *(win_counts(side, its) for side, its in told.items()), *(memory_lasts(trial, side, its) for side, its in told.items()), reach(trial, told)]


def acts(told):
    differs = next((number for number, (a, b) in enumerate(zip(told["with"]["acts"], told["without"]["acts"]), 1) if a != b), None)
    return Link("the option acts", differs is not None, f"try {differs:,} is the first that differs" if differs else
                f"it did nothing in {len(told['with']['acts']):,} tries: the same saves, buttons and finds")


def win_counts(side, its):
    wins = its["stored wins"]
    missed = [state for state, counted in wins.items() if not counted]
    return Link(f"a win counts: {side}", not missed, f"offered as a find, {len(wins) - len(missed)} of {len(wins)} stored wins are kept and counted"
                + f", not {', '.join(missed)}" * bool(missed))


def memory_forecast(samples, frames):
    """The bytes a fork holds at its end, from [(frames, bytes)]: a line through the later half, the first being the start and its
    judging. It falls and rises as retired saves are forgotten: a rise within twice its own error is none. None: too few looks."""
    later = [(at, held) for at, held in samples if at >= samples[-1][0] / 2]
    if len({at for at, _ in later}) < 5:
        return None
    (slope, base), spread = np.polyfit(*zip(*later), 1, cov=True)
    rises = slope > 2 * math.sqrt(spread[0, 0])
    return float(max(max(held for _, held in samples), base + slope * frames if rises else 0))


def memory_lasts(trial, side, its):
    end, limit = memory_forecast(its["memory"], trial.frames), write_budget.bytes_of(trial.memory)
    if end is None:
        return Link(f"memory: {side}", False, "too few looks at it to say: a longer rehearsal (minutes)")
    return Link(f"memory: {side}", end <= limit, f"{end / 2**30:.2f} GB at {trial.frames / 1e6:,.0f}M frames, of {trial.memory}"
                + f": it would be killed; ask for {math.ceil(end * 1.2 / 2**30)}G" * (end > limit))


def expected(trial, its):
    """The kept wins a fork may expect in its budget."""
    return its["kept"] / its["frames"] * trial.frames


def minutes_a_fork(trial, told):
    """(a fork of the slower side as it is expected to end, one that never passes)."""
    def of(its):
        wins, whole = expected(trial, its), trial.frames / its["frames a second"] / 60
        return whole * (1 - math.exp(-wins)) / wins if wins else whole, whole
    return tuple(max(times) for times in zip(*map(of, told.values())))


def reach(trial, told):
    """Whether enough forks of the better side would pass for a difference to show, and which differences that would be."""
    chance = {side: 1 - math.exp(-expected(trial, its)) for side, its in told.items()}
    ok = True if max(chance.values()) >= HALF else None if trial.anyway else False
    said = []
    for side, its in told.items():
        saves = ", ".join(f"{name} {its['start'][name]:,} -> {n:,}" for name, n in its["alive"].items())
        said.append(f"{side}: {its['made']} wins made and {its['kept']} kept in {its['frames'] / 1e6:,.1f}M frames, {its['tries']:,} tries, {its['from the spot']:,} of them from the spot; "
                    f"{chance[side]:.0%} of forks would pass; saves alive: {saves}")
    said += [verdict.said(verdict.would_see(chance["without"], trial.rounds))]
    said += [f"going on anyway: {trial.anyway}"] * bool(trial.anyway) + ["under half: a longer budget, a nearer start, or say why in anyway"] * (ok is False)
    return Link("reach", ok, f"\n{'':26}".join(said))
