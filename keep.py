"""The keep rule: which saves at one place are worth keeping, judged by their visits alone."""
import functools
import math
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
WITH_STRONGEST = "healthiest of nested items by strength, and beside it the strongest of the same items but for counters"  # --keep-strongest: saves with 370 energy lost the lift out of Kraid's Lair to ones with 30, for 5 missiles of room (FINDINGS Dec 23)
RULE = HIGHER_COUNTERS  # the one new saves are kept by; the others are only for replaying older runs


def strength(visit, hoard_list):
    """How strong a save is: its amounts of the proven supplies (hoard.PROVEN) multiplied, so that none makes up for lacking another.
    One missing altogether counts for much: full energy and no missiles is weaker than little energy and 100 missiles."""
    return math.prod(1 + visit.holdings[k] for k, _ in hoard.proven_entries(hoard_list))


def health(visit, hoard_list, rule):
    """How healthy a save is: the items it holds (hoard.items_held), their values added up, so that of two nested sets the one
    holding strictly more comes first (older rules only counted them), then the proven supplies all told (hoard.PROVEN: none
    without --proven-health; multiplied under WITH_STRONGEST: strength), then the spendables all told (Josh, Dec 18)."""
    items = hoard.items_held(visit.holdings, hoard_list)
    held = sum(value for _, value in items) if rule in (HIGHER_COUNTERS, WITH_STRONGEST) else len(items)
    told = lambda entries: sum(visit.holdings[k] for k, _ in entries)
    proven = strength(visit, hoard_list) if rule == WITH_STRONGEST else told(hoard.proven_entries(hoard_list))
    return held, proven, told(hoard.spendable_entries(hoard_list))


def healthier(a, b, hoard_list, rule):
    """Whether visit a replaces b, a save at its place it competes with (rivals). It beats b, or isn't beaten and is
    healthier (health); the bare explorer kept a place's healthiest save."""
    return beats(a, b) or (not beats(b, a) and health(a, hoard_list, rule) > health(b, hoard_list, rule))


def rule_of(policy):
    """The keep rule a run pinned (go_explore.Policy as stored). Refuses a run whose rule this code no longer has:
    replayed by another it would lose saves the run kept. OR3 noted its rule as one_per_place without records."""
    one_healthiest = policy.get("one_per_place") and policy.get("records") is False
    rule = policy.get("keep_rule", HEALTHIEST if one_healthiest else "every save none beats")
    if rule not in (HEALTHIEST, NESTED_ITEMS, HIGHER_COUNTERS, WITH_STRONGEST):
        raise SystemExit(f"this run kept saves by a rule this code no longer has ({rule}): resume or fork it with the commit its "
                         f"chunks ran (chunk_codes in its facts, or runs.code), whose dev shell it needs too. Code from before Dec 22 can't read packed "
                         f"facts: write them back first (python pack_facts.py --unpack). Or, unless it used --fight-progress, start a new run from "
                         f"its saves (--start-saves)")
    return rule


def holds_every_item(a, b, hoard_list):
    """Whether holdings a hold every item holdings b hold (hoard.items_held), as many of each counter."""
    return covers(hoard.items_held(a, hoard_list), hoard.items_held(b, hoard_list))


def covers(items, others):
    """Whether items (hoard.items_held) hold all of others, as many of each counter."""
    held = dict(items)
    return all(held.get(entry, 0) >= value for entry, value in others)


def rivals(rule, visit, visits, hoard_list):
    """Which of visits (the saves at its place) visit competes with under rule: all of them (HEALTHIEST), or those whose
    items it holds all of or that hold all of its own. Saves with items neither way don't compete: both are kept."""
    if rule == HEALTHIEST:
        return list(range(len(visits)))
    return [i for i, old in enumerate(visits) if holds_every_item(visit.holdings, old.holdings, hoard_list)
            or holds_every_item(old.holdings, visit.holdings, hoard_list)]


def contest(rule, visit, visits, hoard_list):
    """visit joining visits (the saves at its place) under rule: (whether one of them keeps it out, the positions of those
    it retires). It must be beaten by nobody and healthier than each rival, and then retires all its rivals. WITH_STRONGEST: see who_stays."""
    if any(beats(old, visit) for old in visits):
        return True, []
    if rule == WITH_STRONGEST:
        stay = who_stays([*visits, visit], hoard_list)
        kept_out = len(visits) not in stay
        return kept_out, [] if kept_out else [k for k in range(len(visits)) if k not in stay]
    competing = rivals(rule, visit, visits, hoard_list)
    kept_out = not all(healthier(visit, visits[k], hoard_list, rule) for k in competing)
    return kept_out, [] if kept_out else competing


def who_stays(visits, hoard_list):
    """The positions of the visits that stay at a place under WITH_STRONGEST: whoever nobody holding all its items is healthier than, and
    whoever nobody holding all its items but for counters is stronger than. Who came first never matters."""
    ranks = [Rank(*weighed(visit.holdings, hoard_list), (-visit.path_length, visit.holdings, visit.copy_kind)) for visit in visits]
    healthier_holder = lambda mine: any(other.health + other.ties > mine.health + mine.ties and covers(other.items, mine.items) for other in ranks)
    stronger_holder = lambda mine: any(other.strongest + other.ties > mine.strongest + mine.ties and mine.real_items <= other.real_items for other in ranks)
    return {k for k, mine in enumerate(ranks) if not (healthier_holder(mine) and stronger_holder(mine))}


class Rank(NamedTuple):
    """What who_stays compares of a visit."""
    items: frozenset
    real_items: frozenset  # but for counters
    health: tuple
    strongest: tuple
    ties: tuple


@functools.lru_cache(maxsize=10_000)  # a place's saves are asked about at every find there
def weighed(holdings, hoard_list):
    """The part of a Rank that holdings alone decide."""
    items = hoard.items_held(holdings, hoard_list)
    real, healthy = hoard.without_counters(items), health(Visit(holdings, 0, 0), hoard_list, WITH_STRONGEST)
    return items, real, healthy, (len(real), healthy[1], *healthy)


def kept(visits, visit):
    """The visits kept at a place when visit joins those: the ones it doesn't beat, and it."""
    return [old for old in visits if not beats(visit, old)] + [visit]


class Kept(NamedTuple):
    """What the archive tells its watchers when it keeps a save."""
    index: int  # the save's position in the archive
    place: tuple
    visit: Visit
    parent: int  # the save whose try found it (-1: none)
    replaces: int  # the beaten save it takes the place of, in attention too (-1: none)
    holds_more: bool  # it holds more than the save it replaces (not just a shorter path)
    look: int  # what its screen shows (nes.sprite_look), or None
    new: bool  # the first save at its place holding its item set (History.first_sighting)
    inherits: bool  # it takes over the tries of the save it replaces (Archive.offer decides; the facts keep it)
    items: frozenset  # the items it holds (hoard.items_held)


class Watcher:
    """Something that follows the archive's saves as they are kept and retired (Archive's watchers)."""

    def kept(self, save):
        pass

    def retired(self, i):
        pass

    def forget(self, live):
        """Only saves live (ascending) are read from here (Archive.forget_retired)."""
        pass
