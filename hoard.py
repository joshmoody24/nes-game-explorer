"""
Which memory bytes are worth hoarding (keep_more, see explorers.supplies and beats), learned from a tally of every
save the run has kept: a fact log of how each byte changed from a save's parent to it, and in which rooms saves held
a byte away from its value at the run's start. The list is a view of the tally, recomputed as the run goes.

A byte qualifies when saves away from its start value sit in several rooms (an object slot's value seen in one room
doesn't), and either it's gained (changes on few parent -> child steps, almost always up: items) or it's spent
(drops far more often than it rises, always in small steps: missiles, energy; enemy health too, which costs little). Junk that slips through costs
little: a spot keeps the extra saves no other beats on every count (FINDINGS "Keep-more instead of place splitting").

Learning from the live saves instead (a sample of parent -> child pairs both still kept) lost the items byte: a
pickup's parent is soon beaten and retired, so its pair leaves the pool, and the list changed at every relearn, each
change recomputing every save (half of each chunk; FINDINGS "gen3" and "Audit (Dec 3, late night)").
"""
import numpy as np

RARE = 0.01  # changes on at most this share of parent -> child steps
ONE_WAY = 0.9  # at least this share of its changes go the same way
MIN_CHANGES = 2
SPENT_RATIO = 2  # a spendable drops at least this many times as often as it is refilled
SMALL = 16  # a change this size or less is a small step
SMALL_SHARE = 0.99  # a spendable's changes are nearly all small steps: of gen6's 442 bytes passing the rest, 20 pass this
MIN_ROOMS = 2  # 3 missed the Morph Ball in a run stalled before it, whose holders span 2 rooms


def new_tally(origin):
    """origin: memory at the run's start. Plain data, so checkpoints load without this module."""
    origin = np.asarray(origin, np.uint8)
    return {"origin": origin.copy(), "up": np.zeros(len(origin), np.int64), "down": np.zeros(len(origin), np.int64),
            "small": np.zeros(len(origin), np.int64), "steps": 0, "away": {}}


def count(tally, parent, child, room):
    """One kept save: child's memory, its parent's (None if unknown), and its room."""
    child = np.asarray(child)
    if parent is not None:
        parent = np.asarray(parent)
        tally["up"] += child > parent
        tally["down"] += child < parent
        tally["small"] += (child != parent) & (np.abs(child.astype(np.int16) - parent) <= SMALL)
        tally["steps"] += 1
    away = tally["away"].get(room)
    tally["away"][room] = (child != tally["origin"]) if away is None else away | (child != tally["origin"])


def merged(a, b):
    """Two tallies of one run (a focused chunk's started as a copy of its chunk's): the larger counts, rooms joined."""
    if a is None or b is None:
        a = a or b
        # Tallies from before small steps were counted (40e3e90) get zeros: count() needs the key
        return None if a is None else a | {"small": a.get("small", np.zeros(len(a["up"]), np.int64))}
    away = dict(a["away"])
    for room, mask in b["away"].items():
        away[room] = mask if room not in away else away[room] | mask
    small = np.maximum(a.get("small", 0), b.get("small", 0)) + np.zeros(len(a["up"]), np.int64)
    return {"origin": a["origin"], "up": np.maximum(a["up"], b["up"]), "down": np.maximum(a["down"], b["down"]),
            "small": small, "steps": max(a["steps"], b["steps"]), "away": away}


def learn(tally):
    """keep_more entries for the qualifying bytes, ascending: things gained (up and staying) and things spent (more
    is better for both; bytes that only go down, mostly object slots, aren't listed)."""
    if tally is None or not tally["steps"]:
        return ()
    _, gained, spent = kinds(tally)
    up, down = tally["up"], tally["down"]
    qualifies = gained | spent
    # Bytes that changed the same number of times each way in the same rooms moved together (324 of 339 in a 3M-frame
    # run: the switch from title screen to play): one of them says what all do, and the rest only slow every compare.
    masks = np.array(list(tally["away"].values())) if tally["away"] else np.zeros((0, len(up)), bool)
    seen, chosen = set(), []
    for b in np.flatnonzero(qualifies):
        key = (int(up[b]), int(down[b]), masks[:, b].tobytes())
        if key not in seen:
            seen.add(key)
            chosen.append(b)
    return tuple(str(b) for b in chosen)


def spendables(tally):
    """{byte: share of steps it changes on} for the spent kind (missiles, energy): what a frugal chain keeps (chains.py)."""
    if tally is None or not tally["steps"]:
        return {}
    rate, _, spent = kinds(tally)
    return {str(b): float(rate[b]) for b in np.flatnonzero(spent)}


CONTROL_SHARE = 0.05  # a spendable the player spends: tries from one save disagree on dropping it in this share of saves


def controllable(emulator, states, columns, rng, tries=10, steps=30):
    """For each memory column, the share of states from which random tries disagree on whether it drops. A resource the
    player spends (missiles, energy) drops on some tries and not others; a timer drops whatever is pressed: on gen9's
    snapshot, held missiles 11%, energy 40%, and 26 of 32 learned spendables 0% (checks/controllable_probe.py, Dec 5)."""
    from controls import FRAMES_PER_STEP, actions, pickable
    buttons = actions(True)
    disagree = np.zeros(len(columns))
    for state in states:
        emulator.load(state)
        before = emulator.memory()[columns].astype(int)
        dropped = []
        for _ in range(tries):
            emulator.load(state)
            action = rng.integers(pickable(buttons))
            for _ in range(steps):
                if rng.random() > 0.9:
                    action = rng.integers(pickable(buttons))
                emulator.run(buttons[action], FRAMES_PER_STEP)
            dropped.append(emulator.memory()[columns].astype(int) < before)
        dropped = np.array(dropped)
        disagree += dropped.any(axis=0) & ~dropped.all(axis=0)
    return disagree / max(len(states), 1)


def kinds(tally):
    """(how often each byte changes per step, the gained ones, the spent ones)."""
    up, down = tally["up"], tally["down"]
    rate = (up + down) / tally["steps"]
    one_way = np.maximum(up, down) / np.maximum(up + down, 1)
    rooms = np.sum(list(tally["away"].values()), axis=0) if tally["away"] else np.zeros(len(up))
    seen = (up + down >= MIN_CHANGES) & (rooms >= MIN_ROOMS)
    gained = seen & (rate <= RARE) & (up > down) & (one_way >= ONE_WAY)  # items, tanks, capacity: go up and stay
    # Spendables (missiles, energy): spent in many small drops, refilled now and then. More is better, as with
    # items; hoarding only what goes up and stays had dropped missiles from the list, so saves at red doors held
    # none (the Nov 24 wall, again in gen5 and gen6; audit, Dec 4 ~11:00).
    small = tally["small"] / np.maximum(up + down, 1)
    # No cap on how often a spendable changes: a 10% cap, tuned on gen6 (energy 9.5%), shut energy out of every run
    # stuck on the first shaft (10.5-13%), whose top saves then held 1-8 energy (FINDINGS "Shaft autopsy").
    spent = seen & (down >= SPENT_RATIO * up) & (up >= 1) & (small >= SMALL_SHARE)
    return rate, gained, spent
