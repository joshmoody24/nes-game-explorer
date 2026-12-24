"""A try's finds on their way into the archive: the one way in for them, whoever asks (go_explore's loop, a trial's control)."""
from typing import NamedTuple

import hoard
from game_position import scroll_at
from keep import Visit
from listening import lasting_holdings
import marks
from nes import world_position
from places import room_of


class Taken(NamedTuple):
    """A find the archive kept."""
    index: int  # its save in the archive
    new: bool  # the first at its place with its item set, not only better than who was there
    state: bytes
    memory: object
    player: tuple  # the player's world position, or (None, None)
    step: int  # of the try, from 0


def take_in(archive, emulator, settings, segment, noted=lambda save: None, contested=None):
    """Offers the archive each find of segment (explorers.Segment) in order, and counts what changed in the bytes of those it kept:
    [Taken]. noted gets each as soon as it is kept, while it is the archive's newest save: a later find of the try may retire it.
    contested, if given, gets each find that met saves at its place: (place, the find as a keep.Visit, its state, the saves it met, those of them it retired, or None: turned away)."""
    taken = []
    start, route = segment.start, archive.paths[segment.start]
    begun, start_state = archive.path_length(start), archive.state(start)  # b"" once retired: its children are tallied without a step
    start_memory = emulator.memory(start_state) if start_state else None
    for (place, alike), (state, length, held, position, look) in segment.candidates:
        if segment.hoard_list != settings.hoard_list:  # explored before a relearn
            held = lasting_holdings(emulator, state, settings, checked_by=segment.hoard_list)
        # Saves past the step a respawn re-placed the try (or whose start's lineage respawned) carry it.
        respawned = archive.respawned[start] or marks.restarted(segment, length, begun)
        path = None if route is None else archive.routes.add(route, segment.actions[:length - begun])
        here = contested and archive.index.get(place, [])[:]
        outcome = archive.offer(place, state, held, start, style=segment.style, look=look, path=path, position=position, respawned=respawned, copy_kind=alike)
        if here:
            contested(place, Visit(held, archive.length(path), alike), state, here, [i for i in here if not archive.active[i]] if outcome else None)
        if outcome:
            memory = emulator.memory(state)
            hoard.count(archive.tally, start_memory, memory, room_of(place))
            player = (None, None) if position is None else world_position(position, scroll_at(settings.game_position, position, emulator.scroll(state)), memory, settings)
            taken.append(Taken(len(archive.places) - 1, outcome == "new", state, memory, player, length - begun - 1))
            noted(taken[-1])
    return taken


def found_something(archive, taken):
    """Whether one of the saves a try left (Taken) is new, or holds more than the save it beat. A shorter path to the same holdings isn't.
    Only noted in the facts (tries.found), for whoever reads a run afterwards: the explorer never does."""
    return any(save.new or archive.holds_more(save.index) for save in taken)
