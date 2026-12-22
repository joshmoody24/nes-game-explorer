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


def health(visit, hoard_list):
    """How healthy a save is: the items it holds (hoard.items_held), then how far along its progress markers say it is
    (--markers), then the spendables all told (Josh, Dec 18)."""
    told = lambda entries: sum(visit.holdings[k] for k, _ in entries)
    return (len(hoard.items_held(visit.holdings, hoard_list)), told(hoard.marker_entries(hoard_list)),
            told(hoard.spendable_entries(hoard_list)))


def healthier(a, b, hoard_list):
    """Whether visit a replaces b, a save at its place it competes with (rivals). It beats b, or isn't beaten and is
    healthier (health); the bare explorer kept a place's healthiest save."""
    return beats(a, b) or (not beats(b, a) and health(a, hoard_list) > health(b, hoard_list))


# How a place's saves compete (Archive.keep_rule). A run keeps its rule for good (go_explore.pin_policy), and a replay
# keeps saves by the rule its run pinned (replay.py).
HEALTHIEST = "healthiest"  # OR3's: the place's one healthiest save
NESTED_ITEMS = "healthiest of nested items"  # one healthiest save per line of item sets: OR3's Ice Beam save lost to a High Jump save, Ice gone for 1.4B frames
RULE = NESTED_ITEMS


def rule_of(policy):
    """The keep rule a run pinned (go_explore.Policy as stored). Refuses a run whose rule this code no longer has:
    replayed by another it would lose saves the run kept. OR3 noted its rule as one_per_place without records."""
    one_healthiest = policy.get("one_per_place") and policy.get("records") is False
    rule = policy.get("keep_rule", HEALTHIEST if one_healthiest else "every save none beats")
    if rule not in (HEALTHIEST, NESTED_ITEMS):
        raise SystemExit(f"this run kept saves by a rule this code no longer has ({rule}): resume or fork it with the commit its "
                         f"chunks ran (chunk_codes in its facts, or runs.code), whose dev shell it needs too. Code from before Dec 22 can't read packed "
                         f"facts: write them back first (python pack_facts.py --unpack). Or, unless it used --fight-progress, start a new run from "
                         f"its saves (--start-saves)")
    return rule


def holds_every_item(a, b, hoard_list):
    """Whether holdings a hold every item holdings b hold (hoard.items_held), as many of each counter."""
    held = dict(hoard.items_held(a, hoard_list))
    return all(held.get(entry, 0) >= value for entry, value in hoard.items_held(b, hoard_list))


def as_far_along(a, b, hoard_list):
    """Whether holdings a are at least as far along as holdings b by every progress marker (--markers)."""
    return all(a[k] >= b[k] for k, _ in hoard.marker_entries(hoard_list))


def rivals(rule, visit, visits, hoard_list):
    """Which of visits (the saves at its place) visit competes with under rule: all of them, or (NESTED_ITEMS) those whose
    items it holds all of or that hold all of its own. Saves with items neither way don't compete: both are kept. Nor do
    saves each further along by another progress marker: a count of kills says nothing about the way out of a maze."""
    if rule == HEALTHIEST:
        return list(range(len(visits)))
    either_way = lambda ahead, old: ahead(visit.holdings, old.holdings, hoard_list) or ahead(old.holdings, visit.holdings, hoard_list)
    return [i for i, old in enumerate(visits) if either_way(holds_every_item, old) and either_way(as_far_along, old)]


def contest(rule, visit, visits, hoard_list):
    """visit joining visits (the saves at its place) under rule: (whether a rival keeps it out, the
    positions of the rivals it retires: all of them). It must be healthier than each rival."""
    competing = rivals(rule, visit, visits, hoard_list)
    kept_out = not all(healthier(visit, visits[k], hoard_list) for k in competing)
    return kept_out, [] if kept_out else competing


def covers(a, b, hoard_list):
    """Whether visit a, at a neighbouring place, makes b's save one between saves (--thin-interior): a holds every item b
    holds and b isn't ahead of it in the keep order (healthier). Path lengths aside: two places' paths don't compare."""
    a, b = a._replace(path_length=0), b._replace(path_length=0)
    return holds_every_item(a.holdings, b.holdings, hoard_list) and (healthier(a, b, hoard_list) or not healthier(b, a, hoard_list))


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
