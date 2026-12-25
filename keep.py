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
STRONGER_STAYS = "healthiest of nested items, one with more proven supplies staying beside one with more items"  # weak saves that had opened Tourian's red door kept every strong one from its place
RULE = STRONGER_STAYS  # the one new saves are kept by; the others are only for replaying older runs


def health(visit, hoard_list, rule):
    """How healthy a save is: the items it holds (hoard.items_held), their values added up, so that of two nested sets the one
    holding strictly more comes first (older rules only counted them), then the proven supplies all told (hoard.PROVEN: none
    without --proven-health), then the spendables all told (Josh, Dec 18)."""
    items = hoard.items_held(visit.holdings, hoard_list)
    held = sum(value for _, value in items) if rule in (HIGHER_COUNTERS, STRONGER_STAYS) else len(items)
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
    if rule not in (HEALTHIEST, NESTED_ITEMS, HIGHER_COUNTERS, STRONGER_STAYS):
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
    items it holds all of or that hold all of its own. Saves with items neither way don't compete: both are kept. Nor, under
    STRONGER_STAYS, does one with more items compete with one with more proven supplies."""
    if rule == HEALTHIEST:
        return list(range(len(visits)))
    nested = [i for i, old in enumerate(visits) if holds_every_item(visit.holdings, old.holdings, hoard_list)
              or holds_every_item(old.holdings, visit.holdings, hoard_list)]
    if rule != STRONGER_STAYS:
        return nested
    return [i for i in nested if not trades_items_for_supplies(visit, visits[i], hoard_list, rule)]


def trades_items_for_supplies(a, b, hoard_list, rule):
    """Whether one of visits a and b holds more items and the other more proven supplies."""
    (items, supplies, _), (other_items, other_supplies, _) = health(a, hoard_list, rule), health(b, hoard_list, rule)
    return (items - other_items) * (supplies - other_supplies) < 0


def contest(rule, visit, visits, hoard_list):
    """visit joining visits (the saves at its place) under rule: (whether one of them keeps it out, the positions of those
    it retires). It must be beaten by nobody and healthier than each rival, and then retires all its rivals."""
    if any(beats(old, visit) for old in visits):
        return True, []
    competing = rivals(rule, visit, visits, hoard_list)
    kept_out = not all(healthier(visit, visits[k], hoard_list, rule) for k in competing)
    return kept_out, [] if kept_out else competing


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
    found_by: int  # the try that found it, or None (a start's save, a trip's arrival)
    rose: tuple  # (hoard entry, how much more of it than its parent holds), or none where the parent was retired before the list changed
    came_back: bool  # its try went through a respawn, its parent's line hadn't


class Watcher:
    """Something that follows the archive's saves as they are kept and retired (Archive's watchers)."""

    def kept(self, save):
        pass

    def retired(self, i):
        pass

    def forget(self, live):
        """Only saves live (ascending) are read from here (Archive.forget_retired)."""
        pass
