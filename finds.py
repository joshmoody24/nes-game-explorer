"""A try's finds on their way into the archive: the one way in for them, whoever asks (go_explore's loop, a trial's control)."""
from typing import NamedTuple

import hoard
from game_position import scroll_at
from listening import lasting_holdings
import marks
from nes import world_position
from places import room_of
from states import unpack


class Taken(NamedTuple):
    """A find the archive kept."""
    index: int  # its save in the archive
    new: bool  # the first at its place with its item set, not only better than who was there
    state: bytes
    memory: object
    player: tuple  # the player's world position, or (None, None)
    step: int  # of the try, from 0


def take_in(archive, emulator, settings, segment, noted=lambda save: None, found_by=None, start_state=None):
    """Offers the archive each find of segment (explorers.Segment) in order, and counts what changed in the bytes of those it kept:
    [Taken]. noted gets each as soon as it is kept, while it is the archive's newest save: a later find of the try may retire it. found_by: the try's number.
    start_state: its start's state, packed, from a caller that still has it."""
    taken = []
    start, route = segment.start, archive.paths[segment.start]
    begun = archive.path_length(start)
    start_state = (start_state or archive.states[start]) if archive.states.live(start) else None  # once retired, its children are tallied without a step
    start_memory = None  # read once a find is kept: most tries keep none
    for (place, alike), (state, length, held, position, look) in segment.candidates:
        if segment.hoard_list != settings.hoard_list:  # explored before a relearn
            held = lasting_holdings(emulator, unpack(state), settings, checked_by=segment.hoard_list)
        # Saves past the step a respawn re-placed the try (or whose start's lineage respawned) carry it.
        respawned = 2 if marks.restarted(segment, length, begun) else int(bool(archive.respawned[start]))
        path = None if route is None else archive.routes.add(route, segment.actions[:length - begun])
        outcome = archive.offer(place, state, held, start, style=segment.style, look=look, path=path, position=position, respawned=respawned, copy_kind=alike, found_by=found_by, packed=True)
        if outcome:
            raw = unpack(state)  # most finds are kept out: those stay packed
            memory = emulator.memory(raw)
            if start_state and start_memory is None:
                start_memory = emulator.memory(unpack(start_state))
            hoard.count(archive.tally, start_memory, memory, room_of(place))
            player = (None, None) if position is None else world_position(position, scroll_at(settings.game_position, position, emulator.scroll(raw)), memory, settings)
            taken.append(Taken(len(archive.places) - 1, outcome == "new", raw, memory, player, length - begun - 1))
            noted(taken[-1])
    return taken


def found_something(archive, taken):
    """Whether one of the saves a try left (Taken) is new, or holds more than the save it beat. A shorter path to the same holdings isn't.
    Only noted in the facts (tries.found), for whoever reads a run afterwards: the explorer never does."""
    return any(save.new or archive.holds_more(save.index) for save in taken)
