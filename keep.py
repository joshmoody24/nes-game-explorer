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
RULE = HIGHER_COUNTERS  # the one new saves are kept by; the others are only for replaying older runs


class Health(NamedTuple):
    """How healthy a save is (health), by what is compared first."""
    items: int
    proven_supplies: int
    spendables: int


def health(visit, hoard_list, rule):
    """How healthy a save is: the items it holds (hoard.items_held), their values added up, so that of two nested sets the one
    holding strictly more comes first (older rules only counted them), then the proven supplies all told (hoard.PROVEN: none
    without --proven-health), then the spendables all told (Josh, Dec 18)."""
    items = hoard.items_held(visit.holdings, hoard_list)
    held = sum(value for _, value in items) if rule == HIGHER_COUNTERS else len(items)
    told = lambda entries: sum(visit.holdings[k] for k, _ in entries)
    return Health(held, told(hoard.proven_entries(hoard_list)), told(hoard.spendable_entries(hoard_list)))


def healthier(a, b, hoard_list, rule):
    """Whether visit a replaces b, a save at its place it competes with (rivals). It beats b, or isn't beaten and is
    healthier (health); the bare explorer kept a place's healthiest save."""
    return beats(a, b) or (not beats(b, a) and health(a, hoard_list, rule) > health(b, hoard_list, rule))


def rule_of(policy):
    """The keep rule a run pinned (go_explore.Policy as stored). Refuses a run whose rule this code no longer has:
    replayed by another it would lose saves the run kept. OR3 noted its rule as one_per_place without records."""
    one_healthiest = policy.get("one_per_place") and policy.get("records") is False
    rule = policy.get("keep_rule", HEALTHIEST if one_healthiest else "every save none beats")
    if rule not in (HEALTHIEST, NESTED_ITEMS, HIGHER_COUNTERS):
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


def contest(rule, visit, visits, hoard_list):
    """visit joining visits (the saves at its place) under rule: (whether one of them keeps it out, the positions of those
    it retires). It must be beaten by nobody and healthier than each rival, and then retires all its rivals."""
    if any(beats(old, visit) for old in visits):
        return True, []
    competing = rivals(rule, visit, visits, hoard_list)
    kept_out = not all(healthier(visit, visits[k], hoard_list, rule) for k in competing)
    return kept_out, [] if kept_out else competing


def kept_out_by(rule, visit, visits, hoard_list):
    """The position in visits of the one that keeps visit out (contest), one that beats it if any does; None: none does."""
    winners = [k for k in rivals(rule, visit, visits, hoard_list) if not healthier(visit, visits[k], hoard_list, rule)]
    return next((k for k in winners if beats(visits[k], visit)), winners[0] if winners else None)


def decided_by(rule, winner, loser, hoard_list):
    """What let winner have loser's place, though loser holds more of something: (the first of Health's fields it leads in, the entry of
    those it leads in most); None: they tie."""
    lead = dict(zip(hoard.entries(hoard_list), map(operator.sub, winner.holdings, loser.holdings)))
    counted = Health(hoard.item_entries_listed(hoard_list), [e for _, e in hoard.proven_entries(hoard_list)], [e for _, e in hoard.spendable_entries(hoard_list)])
    ahead = zip(Health._fields, health(winner, hoard_list, rule), health(loser, hoard_list, rule), counted)
    return next(((name, max(entries, key=lead.get)) for name, won, lost, entries in ahead if won != lost), None)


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
