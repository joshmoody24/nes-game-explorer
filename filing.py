"""
--game-position at a chunk's two ends: at its end a look, in its own tries, for the bytes in which the game itself keeps the camera's position
(whereabouts.py finds them); at the next one's start, every live save filed again where they say it stands.
"""
import dataclasses
import sys
import time

import numpy as np

import facts
import game
import hoard
import keep
import whereabouts
from explorers import BEATEN
from nes import player_indices, world_position

GAME = game.current()
LEARN_TRIES = 4_000  # of a chunk's tries, drawn evenly: over LEARN_STEPS steps between them, at 65-95 a try
LEARN_STEPS = 200_000


def filed(archive, emulator, settings, journal, connection, runs):
    """--game-position, at a chunk's start: the settings with how the game keeps the camera's position, as the run last found
    it (look; runs: this run and the one it goes on from). Found in the last chunk, and another than before,
    it files every live save again."""
    run = next((run for run in runs if run is not None and facts.whereabouts_looks(connection, run)), None)
    looks = facts.whereabouts_looks(connection, run) if run is not None else []
    models = [None] + [model for *_, model in looks]
    settings = dataclasses.replace(settings, whereabouts=models[-1] or "")
    if len(looks) and models[-1] != models[-2] and looks[-1][0] == facts.chunks_written(connection, run) - 1:
        live = np.count_nonzero(archive.active.view())
        count, left = refile(archive, emulator, settings, journal)
        print(f"filed {count} of {live} live saves again; {left} it can't place are left, for the items they hold", file=sys.stderr, flush=True)
    return settings


def look(archive, recordings, settings, journal, connection, run, rng, frames):
    """--game-position, at a chunk's end: looks for how the game itself keeps the camera's position (whereabouts.py) in the
    chunk's own tries, each time the saves made have doubled. A byte can only be found once play has crossed screens its way,
    so a run may find one axis first and both later. What doesn't clearly add up changes nothing: it looks again later."""
    looks = facts.whereabouts_looks(connection, run)
    if recordings.steps() < LEARN_STEPS or (looks and len(archive.places) < 2 * looks[-1][1]):
        return
    began, said = time.perf_counter(), []
    model = whereabouts.better(recordings.play(LEARN_STEPS, player_indices(settings.player_bytes)), whereabouts.read(settings.whereabouts), rng, said.append)
    print(f"game position: {'; '.join(said)} ({time.perf_counter() - began:.0f} s)", file=sys.stderr, flush=True)
    journal.looked_for_whereabouts(len(looks), len(archive.places), model and model.text(), "; ".join(said), frames)


def refile(archive, emulator, settings, journal):
    """Every live save offered again where settings.whereabouts says it is, as a save of its own (its route, habits and
    supplies; no tries yet), and the old one pruned. One the model can't place (a menu, between two screens) is pruned too,
    unless it holds items no save filed holds. Returns how many it filed and how many of the others it left. In the order a
    replay plays them again: the saves, then what was pruned (replay._events)."""
    where, first, filed, unplaced = whereabouts.read(settings.whereabouts), len(archive.places), [], []
    for i in np.flatnonzero(archive.active.view()).tolist():
        state = archive.state(i)
        memory, scroll = emulator.view(state), emulator.scroll(state)
        position, known = where.position(memory, scroll, archive.positions[i] or scroll)
        if archive.places[i] == BEATEN:
            continue
        (filed if known else unplaced).append(i)
        if not known:
            continue
        seen = whereabouts.scroll_at(settings.whereabouts, position, scroll)
        if archive.offer(GAME.place(position, seen, memory, settings), state, archive.holdings[i], path=archive.paths[i], position=position,
                         style=archive.styles[i], look=archive.looks.of(i), respawned=archive.respawned[i], copy_kind=archive.copy_kinds[i]):
            journal.save(len(archive.places) - 1, 0, player=world_position(position, seen, memory, settings))
    item_sets = {hoard.items_held(held, archive.hoard_list): held for held in archive.holdings.at(range(first, len(archive.places)))}
    lone = [i for i in unplaced if not any(keep.holds_every_item(held, archive.holdings[i], archive.hoard_list) for held in item_sets.values())]
    for i in sorted({*filed, *unplaced} - {*lone}):
        archive.prune(i)
    return len(filed), len(lone)
