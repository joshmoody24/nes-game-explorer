"""
Which memory bytes are worth hoarding (keep_more, see explorers.supplies and beats), learned from a tally of every
save the run has kept: a fact log of how each byte changed from a save's parent to it, and in which rooms saves held
a byte away from its value at the run's start. The list is a view of the tally, recomputed as the run goes.

A byte qualifies when it changes on few parent -> child steps, mostly one way, and saves away from its start value
sit in several rooms: items qualify; an object slot's value seen in one room doesn't. Junk that slips through costs
little: a spot keeps the extra saves no other beats on every count (FINDINGS "Keep-more instead of place splitting").

Learning from the live saves instead (a sample of parent -> child pairs both still kept) lost the items byte: a
pickup's parent is soon beaten and retired, so its pair leaves the pool, and the list changed at every relearn, each
change recomputing every save (half of each chunk; FINDINGS "gen3" and "Audit (Dec 3, late night)").
"""
import numpy as np

RARE = 0.01  # changes on at most this share of parent -> child steps
ONE_WAY = 0.9  # at least this share of its changes go the same way
MIN_CHANGES = 2
MIN_ROOMS = 2  # 3 missed the Morph Ball in a run stalled before it, whose holders span 2 rooms


def new_tally(origin):
    """origin: memory at the run's start. Plain data, so checkpoints load without this module."""
    origin = np.asarray(origin, np.uint8)
    return {"origin": origin.copy(), "up": np.zeros(len(origin), np.int64), "down": np.zeros(len(origin), np.int64),
            "steps": 0, "away": {}}


def count(tally, parent, child, room):
    """One kept save: child's memory, its parent's (None if unknown), and its room."""
    child = np.asarray(child)
    if parent is not None:
        parent = np.asarray(parent)
        tally["up"] += child > parent
        tally["down"] += child < parent
        tally["steps"] += 1
    away = tally["away"].get(room)
    tally["away"][room] = (child != tally["origin"]) if away is None else away | (child != tally["origin"])


def merged(a, b):
    """Two tallies of one run (a focused chunk's started as a copy of its chunk's): the larger counts, rooms joined."""
    if a is None:
        return b
    if b is None:
        return a
    away = dict(a["away"])
    for room, mask in b["away"].items():
        away[room] = mask if room not in away else away[room] | mask
    return {"origin": a["origin"], "up": np.maximum(a["up"], b["up"]), "down": np.maximum(a["down"], b["down"]),
            "steps": max(a["steps"], b["steps"]), "away": away}


def learn(tally):
    """keep_more entries for the qualifying bytes, ascending; a byte that mostly goes down counts negated
    ("index:-1"), so more is better either way."""
    if tally is None or not tally["steps"]:
        return ()
    up, down = tally["up"], tally["down"]
    rate = (up + down) / tally["steps"]
    one_way = np.maximum(up, down) / np.maximum(up + down, 1)
    rooms = np.sum(list(tally["away"].values()), axis=0) if tally["away"] else np.zeros(len(up))
    qualifies = (up + down >= MIN_CHANGES) & (rate <= RARE) & (one_way >= ONE_WAY) & (rooms >= MIN_ROOMS)
    # Bytes that changed the same number of times each way in the same rooms moved together (324 of 339 in a 3M-frame
    # run: the switch from title screen to play): one of them says what all do, and the rest only slow every compare.
    masks = np.array(list(tally["away"].values())) if tally["away"] else np.zeros((0, len(up)), bool)
    seen, chosen = set(), []
    for b in np.flatnonzero(qualifies):
        key = (int(up[b]), int(down[b]), masks[:, b].tobytes())
        if key not in seen:
            seen.add(key)
            chosen.append(b)
    return tuple(f"{b}:-1" if down[b] > up[b] else str(b) for b in chosen)
