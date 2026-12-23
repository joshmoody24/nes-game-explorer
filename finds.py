"""A try's finds on their way into the archive: the one way in for them, whoever asks (go_explore's loop, a trial's control)."""
from typing import NamedTuple

import game
import hoard
from nes import world_position
from places import room_of

GAME = game.current()


class Taken(NamedTuple):
    """A find the archive kept."""
    index: int  # its save in the archive
    new: bool  # the first at its place with its item set, not only better than who was there
    state: bytes
    memory: object
    player: tuple  # the player's world position, or (None, None)
    step: int  # of the try, from 0


def take_in(archive, emulator, settings, segment):
    """Offers the archive each find of segment (explorers.Segment) in order, and counts what changed in the bytes it kept. Yields each it kept
    (Taken) before the next is offered, which may retire it: the journal must read it first."""
    start, route = segment.start, archive.paths[segment.start]
    begun, start_state = archive.path_length(start), archive.state(start)  # b"" once retired: its children are tallied without a step
    start_memory = emulator.memory(start_state) if start_state else None
    for (place, alike), (state, length, held, position, look) in segment.candidates:
        if segment.hoard_list != settings.hoard_list:  # explored before a relearn
            held = GAME.holdings(emulator.memory(state), settings)
        # Saves past the step a respawn re-placed the try (or whose start's lineage respawned) carry it.
        respawned = archive.respawned[start] or (segment.respawned_at is not None and length - begun > segment.respawned_at)
        path = None if route is None else archive.routes.add(route, segment.actions[:length - begun])
        outcome = archive.offer(place, state, held, start, style=segment.style, look=look, path=path, position=position, respawned=respawned, copy_kind=alike)
        if outcome:
            memory = emulator.memory(state)
            hoard.count(archive.tally, start_memory, memory, room_of(place))
            player = (None, None) if position is None else world_position(position, emulator.scroll(state), memory, settings)
            yield Taken(len(archive.places) - 1, outcome == "new", state, memory, player, length - begun - 1)


def found_something(archive, taken):
    """Whether a try found something, noted in the facts (Josh, Dec 14: only tries that didn't should count against a save): one of the
    saves it left (Taken) is new, or holds more than the save it beat. A shorter path to the same holdings isn't."""
    return any(save.new or archive.holds_more(save.index) for save in taken)
