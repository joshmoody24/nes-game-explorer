"""The keep rule: which saves at one place are worth keeping, judged by their visits alone."""
import operator
from typing import NamedTuple

import hoard


class Visit(NamedTuple):
    """What the keep rule compares about a save."""
    holdings: tuple  # what it holds of each hoarded byte (GAME.holdings)
    path_length: int
    copy_kind: int  # saves holding the same are copies only when of the same kind (GAME.copy_kind)


def holds_all(a, b):
    """Whether holdings a hold at least as much as holdings b of every hoarded byte."""
    return all(map(operator.ge, a, b))


def beats(a, b):
    """Whether visit a makes visit b unnecessary: a holds at least as much of everything, and either more of something
    or the same, of the same kind, with a path no longer."""
    return holds_all(a.holdings, b.holdings) and (a.holdings != b.holdings or (a.copy_kind == b.copy_kind and a.path_length <= b.path_length))


# How a place's saves compete (Archive.keep_rule). A run keeps its rule for good (go_explore.pin_policy); only a fork goes
# on by another. A replay keeps each chunk's saves by the rule that chunk ran by (replay.rules).
HEALTHIEST = "healthiest"  # OR3's: the place's one healthiest save
NESTED_ITEMS = "healthiest of nested items"  # until Dec 23; one healthiest save per line of item sets: OR3's Ice Beam save lost to a High Jump save, Ice gone for 1.4B frames
HIGHER_COUNTERS = "healthiest of nested items, a higher counter being more"  # saves with Ridley dead, their missile room up from 10 to 85, tied on items and lost their places to junk
FOR_ERRANDS = "healthiest of nested items, and whoever nobody there matches in some proven supply"  # --errands: saves with 380 energy lost the lift out of Kraid's Lair to ones with 30, for 5 missiles of room (FINDINGS Dec 23)
RULE = HIGHER_COUNTERS  # the one new saves are kept by, but for FOR_ERRANDS; the others are only for replaying older runs


def health(visit, hoard_list, rule):
    """How healthy a save is: the items it holds (hoard.items_held), their values added up, so that of two nested sets the one
    holding strictly more comes first (older rules only counted them), then the proven supplies all
    told (--proven-health), then every spendable all told (Josh, Dec 18)."""
    items = hoard.items_held(visit.holdings, hoard_list)
    held = len(items) if rule in (HEALTHIEST, NESTED_ITEMS) else sum(value for _, value in items)
    told = lambda entries: sum(visit.holdings[k] for k, _ in entries)
    return held, told(hoard.proven_entries(hoard_list)), told(hoard.spendable_entries(hoard_list))


def healthier(a, b, hoard_list, rule):
    """Whether visit a replaces b, a save at its place it competes with (rivals). It beats b, or isn't beaten and is
    healthier (health); the bare explorer kept a place's healthiest save."""
    return beats(a, b) or (not beats(b, a) and health(a, hoard_list, rule) > health(b, hoard_list, rule))


def rule_of(policy):
    """The keep rule a run pinned (go_explore.Policy as stored). Refuses a run whose rule this code no longer has:
    replayed by another it would lose saves the run kept. OR3 noted its rule as one_per_place without records."""
    one_healthiest = policy.get("one_per_place") and policy.get("records") is False
    rule = policy.get("keep_rule", HEALTHIEST if one_healthiest else "every save none beats")
    if rule not in (HEALTHIEST, NESTED_ITEMS, HIGHER_COUNTERS, FOR_ERRANDS):
        raise SystemExit(f"this run kept saves by a rule this code no longer has ({rule}): resume or fork it with the commit its "
                         f"chunks ran (chunk_codes in its facts, or runs.code), whose dev shell it needs too. Code from before Dec 22 can't read packed "
                         f"facts: write them back first (python pack_facts.py --unpack). Or, unless it used --fight-progress, start a new run from "
                         f"its saves (--start-saves)")
    return rule


def holds_every_item(a, b, hoard_list):
    """Whether holdings a hold every item holdings b hold (hoard.items_held), as many of each counter."""
    held = dict(hoard.items_held(a, hoard_list))
    return all(held.get(entry, 0) >= value for entry, value in hoard.items_held(b, hoard_list))


def rivals(rule, visit, visits, hoard_list):
    """Which of visits (the saves at its place) visit competes with under rule: all of them (HEALTHIEST), or those whose
    items it holds all of or that hold all of its own. Saves with items neither way don't compete: both are kept."""
    if rule == HEALTHIEST:
        return list(range(len(visits)))
    return [i for i, old in enumerate(visits) if holds_every_item(visit.holdings, old.holdings, hoard_list)
            or holds_every_item(old.holdings, visit.holdings, hoard_list)]


class Verdict(NamedTuple):
    """What becomes of a place when a visit is offered to its saves (contest)."""
    turned_away: bool
    retired: list  # the positions of the saves that go
    displaced: list  # the positions of those whose turn at being tried it takes over; FOR_ERRANDS keeps some of them


def contest(rule, visit, visits, hoard_list):
    """The Verdict on visit joining visits (the saves at its place) under rule. It must be beaten by nobody and healthier than
    each rival, and then retires them all. FOR_ERRANDS: whoever unmatched leaves out goes."""
    if any(beats(old, visit) for old in visits):
        return Verdict(True, [], [])
    if rule == FOR_ERRANDS:
        joined, last = [*visits, visit], len(visits)
        stay = unmatched(joined, hoard_list, [k for k, _ in hoard.proven_entries(hoard_list)])
        if last not in stay:
            return Verdict(True, [], [])
        retired, first = sorted(set(range(last)) - stay), foremost(joined, hoard_list)
        return Verdict(False, retired, sorted(foremost(visits, hoard_list) - first) if last in first else retired)
    competing = rivals(rule, visit, visits, hoard_list)
    if all(healthier(visit, visits[k], hoard_list, rule) for k in competing):
        return Verdict(False, competing, competing)
    return Verdict(True, [], [])


def unmatched(visits, hoard_list, supplies=()):
    """The positions of the visits that some rank leaves standing: nobody else among them holding all their items ranks higher. The
    ranks are health, and the amount of each of supplies (positions in the holdings; errands.py asks the same of a room). A tie goes to
    the healthier, then to the one holding more in all, the shorter path, the earlier."""
    health_ranks = [(*health(visit, hoard_list, FOR_ERRANDS), sum(visit.holdings), -visit.path_length, -k) for k, visit in enumerate(visits)]
    holders = [[j for j, other in enumerate(visits) if holds_every_item(other.holdings, visit.holdings, hoard_list)] for visit in visits]
    rankings = [health_ranks] + [[(visit.holdings[supply], rank) for visit, rank in zip(visits, health_ranks)] for supply in supplies]
    return {k for ranks in rankings for k in range(len(visits)) if ranks[k] == max(ranks[j] for j in holders[k])}


def foremost(visits, hoard_list):
    """The positions of the visits, all those kept at a place, that today's rule would have left there. Under FOR_ERRANDS an ordinary
    try starts from these alone: the others took half the tries of a pretend game and won nothing (FINDINGS Dec 23)."""
    return unmatched(visits, hoard_list)


def kept(visits, visit):
    """The visits kept at a place when visit joins those: the ones it doesn't beat, and it."""
    return [old for old in visits if not beats(visit, old)] + [visit]


class Kept(NamedTuple):
    """What the archive tells its watchers when it keeps a save."""
    index: int  # the save's position in the archive
    place: tuple
    visit: Visit
    parent: int  # the save whose try found it (-1: none)
    replaces: int  # the save whose place it takes, in attention too (-1: none); --errands may keep that one
    holds_more: bool  # it holds more than the save it replaces (not just a shorter path)
    look: int  # what its screen shows (nes.sprite_look), or None
    new: bool  # the first save at its place holding its item set (History.first_sighting)
    inherits: bool  # it takes over the tries of the save it replaces (Archive.offer decides; the facts keep it)
    items: frozenset  # the items it holds (hoard.items_held)
    supplies: tuple  # what it holds of each proven supply (hoard.supplies_held)
    came_from: tuple  # the place its try began at, or None: a start, or a death put it where it is


class Watcher:
    """Something that follows the archive's saves as they are kept and retired (Archive's watchers)."""

    def kept(self, save):
        pass

    def retired(self, i):
        pass

    def forget(self, live):
        """Only saves live (ascending) are read from here (Archive.forget_retired)."""
        pass
