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


def entries(keep_more):
    """A hoard list's entries ("byte" or "byte:scale")."""
    return [e for e in keep_more.split(",") if e and e != "none"]


def listed(keep_more):
    """A hoard list's bytes, as the texts supplies are keyed by."""
    return [e.partition(":")[0] for e in entries(keep_more)]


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


def with_small(tally):
    """Tallies from before small steps were counted (40e3e90) get zeros: count() needs the key."""
    return None if tally is None else tally | {"small": tally.get("small", np.zeros(len(tally["up"]), np.int64))}


def joined(a, b):
    """Two tallies of runs that don't share a start (older checkpoints merged into one archive): the larger counts,
    rooms joined. Not for forks of one run (merged): taking each count's larger on its own mixes counts of different
    forks."""
    if a is None or b is None:
        return with_small(a or b)
    a, b = with_small(a), with_small(b)
    return {"origin": a["origin"], "up": np.maximum(a["up"], b["up"]), "down": np.maximum(a["down"], b["down"]),
            "small": np.maximum(a["small"], b["small"]), "steps": max(a["steps"], b["steps"]), "away": rooms_joined([a, b])}


def rooms_joined(tallies):
    away = {}
    for tally in tallies:
        for room, mask in tally["away"].items():
            away[room] = mask if room not in away else away[room] | mask
    return away


COUNTS = ("up", "down", "small", "steps")


def merged(run, forks, base):
    """
    The run's tally after forks that each started from a copy of base (a chain step's): run plus what each fork
    counted beyond base, for every count; rooms joined. Taking each count's larger across forks on its own (joined)
    mixed counts of different forks: 16 forks whose byte 4217 (missiles) had a small share of 1.000 each merged to 0.983,
    under SMALL_SHARE, and gen13's current missiles left the hoard list for good after its first chain step.
    """
    run, base = with_small(run), with_small(base)
    forks = [with_small(f) for f in forks if f is not None]
    counts = {k: run[k] + sum(f[k] - base[k] for f in forks) for k in COUNTS}
    return {"origin": run["origin"], **counts, "away": rooms_joined([run] + forks)}


def learn(tally, keep=()):
    """keep_more entries for the qualifying bytes, ascending: things gained (up and staying) and things spent (more
    is better for both; bytes that only go down, mostly object slots, aren't listed). keep (ints): bytes listed
    whatever the tally says, and preferred within a group that moved together (the run acquired them: see acquired)."""
    if tally is None or not tally["steps"]:
        return tuple(str(b) for b in sorted(keep))
    _, gained, spent = kinds(tally)
    up, down = tally["up"], tally["down"]
    qualifies = gained | spent
    # Bytes that changed the same number of times each way in the same rooms moved together (324 of 339 in a 3M-frame
    # run: the switch from title screen to play): one of them says what all do, and the rest only slow every compare.
    masks = np.array(list(tally["away"].values())) if tally["away"] else np.zeros((0, len(up)), bool)
    groups = {}
    for b in np.flatnonzero(qualifies):
        groups.setdefault((int(up[b]), int(down[b]), masks[:, b].tobytes()), []).append(int(b))
    chosen = {next((b for b in group if b in keep), group[0]) for group in groups.values()} | set(keep)
    return tuple(str(b) for b in sorted(chosen))


def held(keep_more, blob):
    """{byte: amount} of a save's stored supplies (explorers.supplies) under the hoard list keep_more."""
    return dict(zip(listed(keep_more), np.frombuffer(blob, "<f8") if blob else ()))


def listing(tally, acquired_bytes):
    """The hoard list (keep_more) from the tally, keeping what the run's acquisitions raised (acquired)."""
    return ",".join(learn(tally, acquired(tally, acquired_bytes)))


def dropped(tally):
    """Bytes the run has seen drop in small steps (MIN_CHANGES drops, nearly all changes small): spent, like ammo. An
    existence test: missiles refilled about as often as spent flickered in and out of a ratio test (spent_like)."""
    small = tally["small"] / np.maximum(tally["up"] + tally["down"], 1)
    return (tally["down"] >= MIN_CHANGES) & (small >= SMALL_SHARE)


def acquired(tally, bytes_):
    """Of the bytes the run's acquisitions raised, those to keep hoarded for good: of the gained kind, or dropped in
    small steps (a pickup's ammo). Screen bytes a fresh worker saw rise are neither."""
    _, gained, _ = kinds(tally)
    spent = dropped(tally)
    return {int(b) for b in bytes_ if gained[int(b)] or spent[int(b)]}


def why_not_listed(tally, byte):
    """Why learn leaves byte out, for the log: its counts against each test, and the bytes it moved together with."""
    up, down, small = int(tally["up"][byte]), int(tally["down"][byte]), int(tally["small"][byte])
    rate, gained, spent = kinds(tally)
    rooms = sum(bool(m[byte]) for m in tally["away"].values())
    masks = np.array(list(tally["away"].values())) if tally["away"] else np.zeros((0, len(tally["up"])), bool)
    twins = [int(b) for b in np.flatnonzero((tally["up"] == up) & (tally["down"] == down) & (gained | spent))
             if b != byte and np.array_equal(masks[:, b], masks[:, byte])]
    return {"byte": byte, "up": up, "down": down, "small share": round(small / max(up + down, 1), 4), "rate": float(rate[byte]),
            "rooms": rooms, "gained": bool(gained[byte]), "spent": bool(spent[byte]), "moved with": twins}


def spendables(tally):
    """{byte: share of steps it changes on} for the spent kind (missiles, energy); spendables.controllable tells the
    ones the player spends from timers (checks/controllable_probe.py)."""
    if tally is None or not tally["steps"]:
        return {}
    rate, _, spent = kinds(tally)
    return {str(b): float(rate[b]) for b in np.flatnonzero(spent)}


SPENT_LIKE_SMALL = 0.9  # a spendable's small share, loosened: gen13's missiles fell to 0.942 through a bad merge


def spent_like(tally):
    """Bytes nearly of the spent kind (dropping at least as often as they rise, nearly always in small steps): ammo, when
    the run acquired it, and a hoard list's leaving byte worth a warning. Without the small-step test, a dozen bytes
    warned per relearn."""
    up, down = tally["up"], tally["down"]
    small = tally["small"] / np.maximum(up + down, 1)
    # Dropping at least as often as rising, not SPENT_RATIO times: missiles refilled by enemy drops sat near the ratio (a
    # run's tally: 70 up, 157 down) and left the list for most of a run. No refill needed either: picked up and spent,
    # never refilled yet, they weren't spent-like, and a chain's forks dropped them (pre-missile test, step 0).
    return (down >= up) & (down >= 1) & (small >= SPENT_LIKE_SMALL)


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
