"""Which saves belong together: every key that groups saves by where they are and what they hold. A rule that groups saves
takes its key from here, not from a raw place."""
from places import room_of


def room_group(place, items):
    """The saves in one room holding one item set (hoard.items_held): a save bringing a new item set into a room starts
    a new group."""
    return room_of(place), items
