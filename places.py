"""
The explorer's words, and the functions that read them out of a place. Places are plain tuples, so they pickle as
plain data and work as dictionary keys; these functions are the only code that knows their layout.

save      a game state plus the buttons that reached it from the start state
place     what decides whether a save is new: saves at the same place compete (explorers.beats)
room      a place's coarse part (see room_of): a record's room, else the place's first three fields
supplies  what a save holds of spendable things (missiles, energy; see explorers.supplies). Not part of its place, but
          of two saves at one place, the one with more supplies is kept
measure   a memory byte watched in one room: (room, byte)
record    the place of a new value of a measure: ("record", room, byte, value)
"""
import ast


def is_record(place):
    return place[0] == "record"


SCREEN = 256  # px: a scrolling place's room, what records count in


def is_items(part):
    """Whether a place part is an item set (explorers.item_part)."""
    return isinstance(part, tuple) and part[:1] == ("items",)


def with_items(place):
    """A scroll place, or a record in a scroll room, saved before places carried item sets: holding what the run started
    with."""
    if is_record(place):
        return (place[0], room_with_items(tuple(place[1]))) + tuple(place[2:])
    if place[0] == "scroll" and not is_items(place[-1]):
        return place + (("items",),)
    return place


def items_of(place):
    """A place's item set (("items", (byte, value), ...)), or None."""
    room = tuple(place[1]) if is_record(place) else place
    return room[-1] if room and is_items(room[-1]) else None


def with_item_set(place, items):
    """place with its item set replaced by items (a place without one is returned as is)."""
    if items_of(place) is None:
        return place
    if is_record(place):
        return (place[0], tuple(place[1])[:-1] + (items,)) + tuple(place[2:])
    return place[:-1] + (items,)


def owned(value, step):
    """An item byte's value as places spell it. A counter (step: what one pickup adds, hoard.counter_step; 0: not one)
    splits the map only when it doubles: room for 5, 10, 20 and 40 missiles are four maps, and 15 is 10's."""
    return value if not step or value < step else step << (value // step).bit_length() - 1


def item_set(held, item_bytes):
    """("items", (byte, value), ...) of held [(byte, value)] under the item list item_bytes ({byte: counter step})."""
    return ("items",) + tuple((b, owned(v, item_bytes[b])) for b, v in held if b in item_bytes)


def projected(place, item_bytes):
    """place with its item set as the item list item_bytes spells it now (item_set): a byte that left the list (a junk
    pickup, a byte seen changing outside pickups) no longer splits the map. A byte that joined the list keeps its start
    value in places spelled before (finds are spelled by the main process from their state, with the list of the moment:
    go_explore.spelled)."""
    items = items_of(place)
    return place if items is None else with_item_set(place, item_set(items[1:], item_bytes))


def read(text, item_bytes):
    """A place from its text in the facts, as a run whose item list is item_bytes holds it now: saved before places
    carried item sets, it holds the start's items (with_items); spelled with an older item list, it is projected."""
    return projected(with_items(ast.literal_eval(text)), item_bytes)


def projected_room(room, item_bytes):
    """A room's item set as the item list item_bytes spells it now (projected)."""
    if not room or not is_items(room[-1]):
        return room
    return room[:-1] + (item_set(room[-1][1:], item_bytes),)


def room_with_items(room):
    """A scroll place's room ("room", x, y) saved before rooms carried item sets: holding what the run started with.
    Other rooms (a screen place's ("room", cell)) never carry one."""
    return room + (("items",),) if room[0] == "room" and len(room) == 3 else room


def room_of(place):
    """The room a place is in, a record's room included: ("room", screen x, screen y) for scroll places, plus the item set
    (a room seen with other items is another room)."""
    if is_record(place):
        return tuple(place[1])[:3] + tuple(p for p in tuple(place[1])[3:] if is_items(p))
    if place[0] == "scroll":
        return ("room",) + tuple(place[1:3]) + ((place[-1],) if is_items(place[-1]) else ())
    if place[0] == "screen":
        return ("room", place[1][-1])  # the current picture cell: records and focus count per look, not per history
    return tuple(place[:3])


def measure(record):
    return tuple(record[1]), record[2]


def value(record):
    return record[3]
