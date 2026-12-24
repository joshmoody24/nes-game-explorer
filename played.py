"""
Whether an idea was played on a start's saves before, and so whether the start is fresh for it: measured, never claimed. A rule was reported to hold
on "three unused sets" of saves that were edited copies of the 136 it had been made on (Dec 23).

    python played.py <idea> <game> <start>                  the words to put beside a result. The start by its name (known_starts.py)
    python played.py note <idea> <game> <start> <test>      the same, and notes that the test of this name played the idea there. Races and trials
                                                            write it down themselves; a script of its own does it when its play has told something

- Every play counts, not only what was tuned: who saw the result may have changed the idea by it. A test's own earlier plays don't.
- One save shared with a start the idea was played on: not fresh. No record of which saves it was: nobody can tell, which isn't fresh either.
- It can't see plays on other machines, nor an idea under a new name: so it names every idea played on these saves. The first saves of a run gone on
  from another's are copies with numbers of their own: hence the words on the same run.
"""
import collections
import dataclasses
import functools
import gzip
import json
import re
import sys
import time
from pathlib import Path

import known_starts
import suite
import suite_fork

TRIALS = suite.EXPLORER / "work/trial"
NOTES = known_starts.FOLDER / "played.jsonl"


@dataclasses.dataclass(frozen=True)
class Play:
    test: str
    game: str
    start: str  # its name, for people
    saves: str | None  # what suite_fork.held_by said of it
    asked: frozenset  # the ideas on one side
    shared: frozenset  # those on both sides, which it didn't ask about


def options_in(text):
    """The options in a text, each with its values and written one way: --x=2 is --x 2."""
    return [" ".join(option.split()) for option in re.findall(r"--\S+(?:\s+(?!--)\S+)*", re.sub(r"(--[\w-]+)=", r"\1 ", text))]


def name_of(option):
    """What an option sets: --x 2 and --no-x set x."""
    return option.split()[0].removeprefix("--").removeprefix("no-")


def one_way(idea):
    """An idea's name however it is written: --keep-going=2, --no-keep-going and keep_going are keep-going."""
    return name_of(options_in(idea)[0] if idea.startswith("--") else idea).replace("_", "-")


def ideas_of(arm):
    """What an arm of a race plays: its options, and its branch or commit. Only main itself is none."""
    ref = [word for word in arm.split()[:1] if word != "main" and not word.startswith("--")]
    return frozenset(map(one_way, [*ref, *(option for option in options_in(arm) if not option.startswith("--aim-"))]))


def lines_of(file):
    """The lines of JSON in a file, but for a last one still being written."""
    return [json.loads(line) for line in file.read_bytes().rpartition(b"\n")[0].splitlines()] if file.exists() else []


def plays():
    """Every play recorded on this machine that told something. One without saves that a note settles (its test, at its start) speaks through that
    note, for the note's idea alone."""
    settled = collections.defaultdict(set)
    for line in lines_of(NOTES):
        if "settles" in line:
            settled[line["settles"], line.get("settles_start", line["start"])].add(one_way(line["idea"]))
    left = lambda play: settled[play.test, play.start] if play.saves is None else set()
    return [dataclasses.replace(play, asked=play.asked - left(play), shared=play.shared - left(play)) for play in [*of_races(), *of_trials()]] + of_notes()


def of_races():
    sides = {}
    for line in lines_of(suite.FORKS):
        if "passed" in line and "case" in line:
            saves = line.get("saves", suite_fork.POWER_ON if line["kind"] == "power-on" else None)
            sides.setdefault((f"race {line['race']}", line["game"], line.get("start") or f"the start of {line['case']}", saves), {}).setdefault(line["arm"], ideas_of(line["arm"]))
    return [play_of(*played, sides=list(its.values())) for played, its in sides.items()]


def of_trials():
    for begun in sorted(TRIALS.glob("*/begun.json")):
        trial = json.loads(begun.read_text())["trial"]
        both, change = (list(map(one_way, options_in(trial[side]))) for side in ("both", "change"))
        told = [line for line in lines_of(begun.with_name("forks.jsonl")) if "passed" in line]
        game = next((game for game, case in suite.cases() if case["name"] == trial["event"]), "")
        for saves in {line.get("saves", suite_fork.POWER_ON if trial["start"] == "power-on" else None) for line in told}:
            yield play_of(begun.parent.name, game, Path(trial["start"]).stem, saves, sides=[{*both, *change}, {*both}])


def of_notes():
    return [play_of(line["test"], line["game"], line["start"], line["saves"], sides=[{one_way(line["idea"])}, ()]) for line in lines_of(NOTES)]


def play_of(test, game, start, saves, sides):
    shared = frozenset.intersection(*map(frozenset, sides)) if len(sides) > 1 else frozenset()
    return Play(test, game, start, saves, frozenset().union(*sides) - shared, shared)


def saves_at(start):
    return suite_fork.held_by(start, known_starts.HELD, known_starts.listed_as(start))


@functools.cache
def held(saves):
    """(the saves, the runs that led to them) a record names; None where nobody can tell."""
    file = known_starts.HELD / f"{saves}.json.gz"
    if saves in (suite_fork.CANT_SAY, suite_fork.POWER_ON) or not file.exists():
        return None
    told = json.loads(gzip.decompress(file.read_bytes()))
    return frozenset((began, row) for began, rows in told["saves"].items() for row in rows), told["line"]


def says_whose(saves):
    return (its := held(saves)) is not None and suite_fork.NO_RUN_KNOWN not in its[1].values()


def fresh(idea, game, start, test=""):
    """(whether no other test is known to have played the idea on any save of a start file, that in words). test: the one that asks."""
    idea, name, saves = one_way(idea), Path(start).stem, saves_at(start)
    if saves == suite_fork.POWER_ON:
        return True, "power-on: every run from there is a new history"
    cant_tell = f"nobody can tell whether {name} is fresh for {idea}"
    if saves is None:
        return False, f"{cant_tell}: it doesn't say which run its saves are from"
    if not (known := plays()):
        return False, f"{cant_tell}: this machine has no record of any play"
    (mine, line), before = held(saves), [play for play in known if play.game in (game, "") and play.saves != suite_fork.POWER_ON]
    share = lambda play: len(mine & its[0]) if (its := held(play.saves)) else 0
    of_idea = [play for play in before if idea in play.asked | play.shared]
    others = [play for play in of_idea if play.test != test]
    most, unsure = max(others, key=share, default=None), sorted({f"{play.start} by {play.test}" for play in others if not says_whose(play.saves)})
    same = sorted({play.start for play in others if (its := held(play.saves)) and its[1].keys() & line.keys()})
    if most and share(most):
        words = f"{name} is NOT FRESH for {idea}: {share(most):,} of its {len(mine):,} saves are in {most.start}, where {most.test} played it"
        words += " (on both sides: it wasn't asked about there)" if idea in most.shared else ""
    elif unsure:
        words = f"{cant_tell}: it was played on {', '.join(unsure[:3])}{f' and {len(unsure) - 3} more' if unsure[3:] else ''}, and no record says which saves those were"
    else:
        words = f"{name} is fresh for {idea}: no record on this machine of its being played on any of these {len(mine):,} saves"
        if suite_fork.NO_RUN_KNOWN in line.values():
            words = f"{cant_tell}: it is a lone state that doesn't say which run it is from (one made by hand belongs in the list of starts)"
        if same:
            words = f"{cant_tell}: it is of the SAME RUN, or one gone on from it, as {', '.join(same)}, where it was played, and its saves there are copies with numbers of their own"
    if twins := sorted({f"{play.start} ({share(play):,} of {len(mine):,})" for play in of_idea if play.test == test and play.saves != saves and share(play)} |
                       {f"{play.start} (the very same saves)" for play in of_idea if play.test == test and play.saves == saves and play.start != name}):
        words += f". In this very test it counts as ONE START with {', '.join(twins)}"
    tried = sorted(frozenset().union(*(play.asked for play in before if share(play))) - {idea})
    return not (most and share(most) or unsure or same or not says_whose(saves)), f"{words}. Other ideas played on some of its saves: {', '.join(tried) or 'none known'}"


def note(idea, game, start, test, **more):
    """Writes down that test played the idea on a start of the list and it told something: what fresh said of it before, to stand beside the result."""
    file = known_starts.named(game, start).file
    _, words = fresh(idea, game, str(file), test)
    NOTES.parent.mkdir(parents=True, exist_ok=True)
    suite.added(NOTES, json.dumps({"at": time.strftime("%F %H:%M"), "idea": idea, "game": game, "start": start, "saves": saves_at(str(file)), "test": test} | more) + "\n")
    return words


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["note", idea, game, start, test]:
            print(note(idea, game, start, test))
        case [idea, game, start]:
            print(fresh(idea, game, str(known_starts.named(game, start).file))[1])
        case _:
            sys.exit(__doc__)
