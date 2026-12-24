"""
Old roads: the buttons of the saves that got to a room, pressed again to see which places they passed. From any of those places it is known how far that room still is,
and what to press.
"""
from collections import defaultdict
from heapq import heappop, heappush
from typing import NamedTuple

import explorers
import game_position
import workers
from controls import FRAMES_PER_STEP, actions
from places import room_of

LINES = 10  # saves' lines, as many as trips a leg sends (goals.TRIPS)


class Stretch(NamedTuple):
    """A line from one live save to the next live one on it."""
    state: bytes
    position: tuple
    buttons: bytes


class Roads:
    """passed: for each stretch, the places its steps came by (walked)."""

    def __init__(self, stretches, passed, goal):
        into, places = defaultdict(list), set()
        for stretch, came_by in zip(stretches, passed, strict=True):
            for (place, step), (after, end) in zip(came_by, came_by[1:]):
                into[after].append((place, stretch.buttons[step:end]))
                places |= {place, after}
        self.near, self.onward = {}, {}  # place -> the frames from there to goal; -> (the buttons that lead on, the place they led to)
        queue = [(0, k, place, None) for k, place in enumerate(sorted(place for place in places if room_of(place) == goal))]
        order = len(queue)
        while queue:
            frames, _, place, onward = heappop(queue)
            if place in self.near:
                continue
            self.near[place], self.onward[place] = frames, onward
            for before, buttons in into[place]:
                heappush(queue, (frames + len(buttons) * FRAMES_PER_STEP, order := order + 1, before, (buttons, place)))

        self.entered, self.left = {}, {}  # room -> the most and the least frames from a place of it to goal
        for place, frames in self.near.items():
            self.entered[room_of(place)] = max(frames, self.entered.get(room_of(place), 0))
            self.left[room_of(place)] = min(frames, self.left.get(room_of(place), frames))

    def share(self, place, start, end):
        """How much of the way from room start to room end is still ahead of place: all of it, as far as anybody knows, beside the roads."""
        here = self.near.get(place, self.entered.get(room_of(place)))
        if here is None or start not in self.entered or start == end:
            return 1
        behind = self.entered.get(end, self.left[start])
        return min(1, max(0, (here - behind) / (self.entered[start] - behind))) if self.entered[start] > behind else 1

    def buttons(self, place, steps):
        """What to press from place on, at most so many steps of it."""
        pressed = b""
        while (onward := self.onward[place]) and len(pressed) < steps:
            pressed, place = pressed + onward[0], onward[1]
        return pressed[:steps]


def stretches(archive, goal):
    """Those of the lines of up to LINES live saves in the room goal: one after another the save whose line adds most to those taken before it."""
    routes = archive.routes
    live = {archive.paths[i]: i for standing in archive.index.values() for i in standing if archive.paths[i] is not None}
    ends = sorted((archive.paths[i] for place, standing in archive.index.items() if room_of(place) == goal for i in standing if archive.paths[i] is not None))
    taken, found = set(), []
    for _ in range(LINES):
        lines = {end: new_part(routes, end, taken) for end in ends}
        end = max(ends, key=lambda end: sum(len(routes.tail[route]) for route in lines[end]), default=None)
        if end is None or not lines[end]:
            break
        taken |= set(lines[end])
        found.append(end)
    pieces = {}
    for end in found:
        buttons, route = b"", end
        while route >= 0:
            buttons, route = routes.tail[route] + buttons, routes.parent[route]
            if route in live:
                if (route, buttons) in pieces:
                    break
                i = live[route]
                pieces[route, buttons] = Stretch(archive.state(i), archive.positions[i], buttons)
                buttons = b""
    return list(pieces.values())


def new_part(routes, route, taken):
    """The routes on the way to route that aren't taken yet."""
    part = []
    while route >= 0 and route not in taken:
        part.append(route)
        route = routes.parent[route]
    return part


def walked(settings, anchors, stretch):
    """[(place, step)]: where the stretch is at its start, and each time that changes where the count is sure of it."""
    emulator, buttons = workers.emulator(), actions(True)
    emulator.load(stretch.state)
    camera = game_position.followed(settings, emulator, stretch.state, stretch.position, dict(anchors))
    place_now = lambda state: explorers.GAME.place(camera.position, camera.scroll, emulator.view(state), settings)
    came_by = [(place_now(stretch.state), 0)]
    for step, press in enumerate(stretch.buttons, 1):
        emulator.run(buttons[press], FRAMES_PER_STEP)
        state = emulator.save()
        camera.step(state)
        if camera.sure and (place := place_now(state)) != came_by[-1][0]:
            came_by.append((place, step))
    return came_by
