"""The keep rule: which saves at one place are worth keeping, judged by their visits alone."""
from typing import NamedTuple

import hoard


class Visit(NamedTuple):
    """What the keep rule compares about a save."""
    holdings: tuple  # what it holds of each hoarded byte (GAME.holdings)
    path_length: int
    copy_kind: int  # saves holding the same are copies only when of the same kind (GAME.copy_kind)
    at_rest: bool = False  # the player stays put when left alone (explorers.at_rest); False when not asked (--keep-at-rest)


def holds_all(a, b):
    """Whether holdings a hold at least as much as holdings b of every hoarded byte."""
    return all(x >= y for x, y in zip(a, b))


def beats(a, b):
    """Whether visit a makes visit b unnecessary: a holds at least as much of everything, and either more of something
    or the same, of the same kind, with a path no longer. Only a visit at rest makes one at rest unnecessary."""
    return (a.at_rest or not b.at_rest) and holds_all(a.holdings, b.holdings) and (a.holdings != b.holdings or (a.copy_kind == b.copy_kind and a.path_length <= b.path_length))


def progress(visit, hoard_list):
    """How far a save went on its room's progress byte (hoard.placed), alone in a tuple; () when nothing is listed."""
    return tuple(visit.holdings[k] for k in hoard.progress_listed(hoard_list))


def health(visit, hoard_list, rule=None):
    """How healthy a save is: the items it holds (hoard.items_held), then the spendables all told (Josh, Dec 18). Under
    PROGRESS_FIRST, how far it went on progress (hoard.placed) comes between."""
    spendables = sum(visit.holdings[k] for k, _ in hoard.spendable_entries(hoard_list))
    items = len(hoard.items_held(visit.holdings, hoard_list))
    return (items, sum(progress(visit, hoard_list)), spendables) if rule == PROGRESS_FIRST else (items, spendables)


def healthier(a, b, hoard_list, rule=None):
    """Whether visit a replaces b, a save at its place it competes with (rivals). It beats b, or isn't beaten and is
    healthier (health); the bare explorer kept a place's healthiest save."""
    return beats(a, b) or (not beats(b, a) and health(a, hoard_list, rule) > health(b, hoard_list, rule))


# How a place's saves compete (Archive.keep_rule). A run keeps its rule for good (go_explore.pin_policy), and a replay
# keeps saves by the rule its run pinned (replay.py), so the older rules stay for replaying older runs.
UNBEATEN = "unbeaten"  # runs pinned before Dec 19: every save no other save there beats
HEALTHIEST = "healthiest"  # Dec 19 --one-per-place: the place's one healthiest save
NESTED_ITEMS = "healthiest of nested items"  # one healthiest save per line of item sets: OR3's Ice Beam save lost to a High Jump save, Ice gone for 1.4B frames
# --fight-progress (temporary): the rooms' progress listed (hoard.progress_entries). OR3 never killed Kraid: a save
# that hurt him had spent missiles or energy, and the next healthier arrival at its place retired it (FINDINGS Dec 20).
PROGRESS_LINE = "healthiest of nested items, one per line of progress"  # a save further on progress isn't retired by a healthier one
PROGRESS_FIRST = "healthiest of nested items, progress before supplies"  # health counts progress after items
AT_REST_TOO = "healthiest of nested items, and one at rest"  # --keep-at-rest (temporary)
RULE = NESTED_ITEMS
LISTS_PROGRESS = (PROGRESS_LINE, PROGRESS_FIRST)


def rule_of(policy):
    """The keep rule a run pinned (go_explore.Policy as stored)."""
    return policy.get("keep_rule") or (HEALTHIEST if policy.get("one_per_place") else UNBEATEN)


def kept_records(policy):
    """Whether a run may have kept record saves (go_explore.Policy as stored): runs pinned before Dec 19 noted no keep
    rule and kept them unless --no-records."""
    return policy.get("records", "keep_rule" not in policy)


def holds_every_item(a, b, hoard_list):
    """Whether holdings a hold every item holdings b hold (hoard.items_held), as many of each counter."""
    held = dict(hoard.items_held(a, hoard_list))
    return all(held.get(entry, 0) >= value for entry, value in hoard.items_held(b, hoard_list))


def rivals(rule, visit, visits, hoard_list):
    """Which of visits (the saves at its place) visit competes with under rule: all of them, or (NESTED_ITEMS) those whose
    items it holds all of or that hold all of its own. Saves with items neither way don't compete: both are kept."""
    if rule == HEALTHIEST:
        return list(range(len(visits)))
    return [i for i, old in enumerate(visits) if holds_every_item(visit.holdings, old.holdings, hoard_list)
            or holds_every_item(old.holdings, visit.holdings, hoard_list)]


def spares(a, b, hoard_list):
    """Under AT_REST_TOO, whether visit a leaves b alone however healthy a is: b is at rest, a isn't, and they hold the
    same items."""
    return b.at_rest and not a.at_rest and hoard.items_held(a.holdings, hoard_list) == hoard.items_held(b.holdings, hoard_list)


def contest(rule, visit, visits, hoard_list):
    """visit joining visits (the saves at its place) under rule (not UNBEATEN): (whether a rival keeps it out, the
    positions of the rivals it retires). It must be healthier than each rival; under PROGRESS_LINE only rivals at least
    as far on progress keep it out, and it retires only those no further. Under AT_REST_TOO a moving visit neither keeps
    out nor retires one at rest holding the same items (spares)."""
    competing = rivals(rule, visit, visits, hoard_list)
    if rule == PROGRESS_LINE:
        went = progress(visit, hoard_list)
        ahead = [k for k in competing if holds_all(progress(visits[k], hoard_list), went)]
        competing = [k for k in competing if holds_all(went, progress(visits[k], hoard_list))]
    elif rule == AT_REST_TOO:
        ahead = [k for k in competing if not spares(visits[k], visit, hoard_list)]
        competing = [k for k in competing if not spares(visit, visits[k], hoard_list)]
    else:
        ahead = competing
    if not all(healthier(visit, visits[k], hoard_list, rule) for k in ahead):
        return True, []
    return False, [k for k in competing if healthier(visit, visits[k], hoard_list, rule)]


def covers(a, b, hoard_list, rule=None):
    """Whether visit a, at a neighbouring place, makes b's save one between saves (--thin-interior): a holds every item b
    holds and b isn't ahead of it in the keep order (healthier). Path lengths aside: two places' paths don't compare."""
    a, b = a._replace(path_length=0), b._replace(path_length=0)
    return holds_every_item(a.holdings, b.holdings, hoard_list) and (healthier(a, b, hoard_list, rule) or not healthier(b, a, hoard_list, rule))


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
