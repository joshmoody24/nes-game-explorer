"""
Choosing a split chain's next heads from what a step's forks found (chain.py in a run; autochain.py on branch autochain
should import this rather than keep its copy). No grading: positions are the explorer's dead-reckoned ones, places and
the place graph its own.

- Holders: saves on lineages that never respawned that kept the haul, at least the head's amount of every gained hoarded byte (items, tanks, capacity:
  capacity stands in for what it holds, so spending a missile at a door doesn't drop a holder).
- Heads: each live direction's furthest usable holder (up, down, left, right), then SPREAD heads by farthest-point
  sampling over the place graph (hops follow the explorer's own moves, so an elevator or a door is one hop: elevator
  areas are never an axis extreme), skipping places the run and chain already covered.
- A direction whose pick didn't move (found in its fork's first MOVED_FRAMES, or the same spot as a start) keeps its
  head, raced again; one whose head's forks found no chain-new places QUIET_STEPS steps running stops (quiet_streaks).
  A pick at the same spot as an earlier one shares it.
"""
from collections import deque

import numpy as np

DIRECTIONS = {"up": (1, -1), "down": (1, 1), "left": (0, -1), "right": (0, 1)}  # (axis, sign): extreme = max of sign * position
SPREAD = 2  # spread heads per step, beside the axis extremes
MOVED_FRAMES = 1000  # a pick its fork found this early is the start again (sp1's dead directions: ~200 frames in)
NEAR_HOPS = 3  # a place this few hops from a start or head is the same spot
SCREEN_HOPS = 12  # ... and so is one within a screen and this few hops (a hop count alone splits a room into many places)
SCREEN = (256, 240)
QUIET_STEPS = 2
CANDIDATES = 200  # per direction, the furthest holders checked for usability


def holds(save, start, gained):
    """Whether a save ({"held": {byte: amount}, "respawned"}) is a holder: it kept at least start's amount of every gained
    hoarded byte, on a lineage that never respawned (a game over's continue isn't where the haul was carried)."""
    return not save["respawned"] and all(save["held"].get(b, -np.inf) >= start[b] for b in gained if b in start)


def graph(edges):
    adjacency = {}
    for a, b in edges:
        if a != b:
            adjacency.setdefault(a, set()).add(b)
            adjacency.setdefault(b, set()).add(a)
    return adjacency


def hops_from(adjacency, sources):
    """Fewest edges (either way) from any source to each place."""
    distance = dict.fromkeys(sources, 0)
    queue = deque(sources)
    while queue:
        place = queue.popleft()
        for other in adjacency.get(place, ()):
            if other not in distance:
                distance[other] = distance[place] + 1
                queue.append(other)
    return distance


def same_spot(place, position, center):
    """Whether a place (at position) is the same spot as a center (position, {place: hops from it})."""
    hops = center[1].get(place, np.inf)
    near = None not in center[0] and abs(position[0] - center[0][0]) < SCREEN[0] and abs(position[1] - center[0][1]) < SCREEN[1]
    return hops <= NEAR_HOPS or (near and hops <= SCREEN_HOPS)


def pick_heads(heads, pool, adjacency, starts, usable, covered=frozenset()):
    """
    heads: {direction: its current head's key} of the live directions; pool: {key: {"x", "y", "place", "found"}} of the
    holders; starts: {head key: (place, position)}; usable(key): not a frozen frame; covered: places the run and chain
    held before the step. A direction whose pick didn't move keeps its head, raced again (sp3: dropping one cut out the
    winning line, which re-raced the door room for a step).
    Returns {role: (key, hops from the starts, the role it merged with or None)}.
    """
    start_centers = {key: (position, hops_from(adjacency, [place])) for key, (place, position) in starts.items()}
    from_starts = {}
    for _, hops in start_centers.values():
        from_starts = {p: min(d, from_starts.get(p, d)) for p, d in hops.items()}
    picks, centers = {}, {}
    position = lambda key: (pool[key]["x"], pool[key]["y"])
    for d, head in heads.items():
        axis, sign = DIRECTIONS[d]
        ranked = sorted(pool, key=lambda key: sign * position(key)[axis], reverse=True)[:CANDIDATES]
        key = next((key for key in ranked if pool[key]["found"] >= MOVED_FRAMES and usable(key)), None)
        if key is None or any(same_spot(pool[key]["place"], position(key), c) for c in start_centers.values()):
            picks[d] = (head, 0, next((r for r, p in picks.items() if p[0] == head and not p[2]), None))
            continue
        merged = next((r for r, c in centers.items() if same_spot(pool[key]["place"], position(key), c)), None)
        picks[d] = (key, from_starts.get(pool[key]["place"]), merged)
        if not merged:
            centers[d] = (position(key), hops_from(adjacency, [pool[key]["place"]]))
    by_place = {}
    for key, v in pool.items():
        if v["found"] >= MOVED_FRAMES and v["place"] not in covered:
            by_place.setdefault(v["place"], []).append(key)
    all_centers = list(start_centers.values()) + list(centers.values())
    for i in range(SPREAD):
        distance = {p: min(c[1].get(p, np.inf) for c in all_centers) for p in by_place}
        for place in sorted((p for p in by_place if np.isfinite(distance[p])), key=distance.get, reverse=True):
            key = next((key for key in sorted(by_place[place], key=lambda key: pool[key]["found"])
                        if not any(same_spot(place, position(key), c) for c in all_centers) and usable(key)), None)
            if key is not None:
                picks[f"s{i}"] = (key, from_starts.get(place), None)
                all_centers.append((position(key), hops_from(adjacency, [place])))
                break
    return picks


def quiet_streaks(new_places, streaks):
    """The fair tally: each direction is credited with every chain-new place its head's forks found, shared or not.
    new_places: {direction: that count this step}; streaks: {direction: steps running it found none}. Returns the new
    streaks and the directions to drop (none two steps running)."""
    streaks = {d: streaks.get(d, 0) + 1 if n == 0 else 0 for d, n in new_places.items()}
    return streaks, sorted(d for d, n in streaks.items() if n >= QUIET_STEPS)
