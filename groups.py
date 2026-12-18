"""Which saves belong together: every key that groups saves by where they are and what they hold. A rule that groups saves
takes its key from here, not from a raw place, so a room's record places stay one choice group everywhere."""
import hoard
from places import is_record, room_of

NO_ITEM = None  # stands for an item entry in the pairs of saves holding none


def choice_group(place):
    """What choice splits weight over: a room's record places count as one, ("record", room), so progress inside a
    fight is explored without crowding out the map."""
    return place[:2] if is_record(place) else place


def room_group(place, items):
    """The saves in one room holding one item set (hoard.items_held): a save bringing a new item set into a room starts
    a new group."""
    return room_of(place), items


def pair_entries(items):
    """The item entries of the (item entry, room) pairs a save holding items is of: the entries it holds, sorted, or
    NO_ITEM, so a save holding none still has its room's pair."""
    return tuple(sorted(entry for entry, _ in items)) or (NO_ITEM,)


def trim_group(place, copy_kind, held, hoard_list):
    """The saves value_trim keeps a few of: one place, one kind of save (GAME.copy_kind), one holdings group
    (hoard.holdings_group)."""
    return place, copy_kind, hoard.holdings_group(held, hoard_list)
