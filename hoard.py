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

import game

GAME = game.current()


def entries(keep_more):
    """A hoard list's entries ("byte" or "byte:scale")."""
    return [e for e in keep_more.split(",") if e and e != "none"]


def parse_hold(text):
    """{byte (int): amount} of a --hold text ("4217=5,4219=1")."""
    return {int(b): float(amount) for b, _, amount in (item.partition("=") for item in text.split(",") if item)}


def scale_list(keep_more):
    """Each entry's scale, in list order (duplicates kept): how supplies line up with a hoard list."""
    return [float(scale or 1) for _, _, scale in (e.partition(":") for e in entries(keep_more))]


def scales(keep_more):
    """{byte (int): scale} of a hoard list's entries, in list order: a supplies value times its scale is the byte's memory value."""
    return {int(b): float(scale or 1) for b, _, scale in (e.partition(":") for e in entries(keep_more))}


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
        tally["small"] += (child != parent) & (np.abs(child.astype(np.int16) - parent) <= GAME.small)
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
    under GAME.small_share, and gen13's current missiles left the hoard list for good after its first chain step.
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


def supplies_blob(held, keep_more):
    """A save's supplies (explorers.supplies, under hoard list keep_more) as stored: the memory values as bytes, one
    each, when every one is a whole number 0-255 (always, so far: float64 made supplies 75% of gen16's 22 GB of saves),
    else float64 each."""
    scale = scale_list(keep_more)
    assert len(held) == len(scale), f"{len(held)} supplies under a hoard list of {len(scale)} entries"
    values = np.asarray(held, float) * np.array(scale)
    whole = np.rint(values)
    if len(values) and np.all(whole == values) and np.all((whole >= 0) & (whole <= 255)):
        return whole.astype(np.uint8).tobytes()
    return np.asarray(held, "<f8").tobytes()


def stored_supplies(blob, keep_more):
    """A save's supplies from their stored blob (supplies_blob), either form: one byte per entry (memory values, divided
    by the entries' scales) or float64 per entry (rows written before Dec 6)."""
    if not blob:
        return ()
    scale = scale_list(keep_more)
    if len(blob) == len(scale):
        return tuple((np.frombuffer(blob, np.uint8) / np.array(scale)).tolist())
    return tuple(np.frombuffer(blob, "<f8").tolist())


SHARED_AT_MOST = 200_000
_numbers, _shared = {}, {}


def shared(held):
    """
    held (a save's supplies) as the one tuple kept for its values, made of the one float kept for each value. Saves
    mostly hold what another holds (12% of a chunk's 13K rows held supplies no other row did), and a tuple of its own
    floats is ~3 KB at 100 hoarded bytes: most of what a row cost the main process, and a worker a visit. Forgetting
    them all when there are too many only costs sharing with the ones forgotten.
    """
    try:
        return _shared[held]
    except KeyError:
        if len(_shared) >= SHARED_AT_MOST:
            _shared.clear()
        own = tuple([_numbers.setdefault(x, x) for x in held])
        return _shared.setdefault(own, own)


def held(keep_more, blob):
    """{byte: amount} of a save's stored supplies (explorers.supplies) under the hoard list keep_more."""
    return dict(zip(listed(keep_more), stored_supplies(blob, keep_more)))


def listing(tally, freezes, pinned=()):
    """The hoard list (keep_more) from the tally, keeping what the run's pickups gave (acquired) and pinned (ints: a
    chain archive's haul, which its own tally may stop finding ammo)."""
    return ",".join(learn(tally, acquired(tally, freezes) | set(pinned)))


def seen_dropping(tally):
    """Bytes the run has seen drop in small steps (nearly all changes small), like ammo; kinds()'s
    spent kind also wants them dropping far more often than rising. An existence test: missiles refilled about as often as spent flickered in and out of a drops-versus-rises ratio test."""
    small = tally["small"] / np.maximum(tally["up"] + tally["down"], 1)
    return (tally["down"] > 0) & (small >= GAME.small_share)


def freezes_by_save(rows):
    """{(row, at frames): {byte: value}} of acquisitions [(row, at frames, byte, value)]: what one freeze raised at one save."""
    grouped = {}
    for row, at, byte, value in rows:
        grouped.setdefault((row, at), {})[byte] = value
    return grouped


def ammo(tally, freezes):
    """
    What the run can spend that pickups gave: bytes seen dropping in small steps, raised in a freeze (freezes: {byte:
    value} of the bytes acquisitions raised together, explorers.watched_freeze) that the game's ammo_companion rule
    accepts beside the freeze's bytes that are gained and never drop.
    """
    _, gained, _ = kinds(tally)
    drops = seen_dropping(tally)
    permanent = gained & ~drops
    return {int(b) for f in freezes for b in f if drops[int(b)] and GAME.ammo_companion(f, b, permanent)}


def acquired(tally, freezes):
    """Of the bytes the run's acquisitions raised ({byte: value} per freeze), those to keep hoarded for good: of the
    gained kind, or ammo (its pickups' spendables). Screen and timer bytes a fresh worker saw rise are neither."""
    _, gained, _ = kinds(tally)
    return {int(b) for f in freezes for b in f if gained[int(b)]} | ammo(tally, freezes)


def item_bytes(tally, freezes, in_play=()):
    """The bytes that say which items a save holds: raised in a pickup's freeze (freezes, as acquired), of the
    gained kind, not seen dropping in small steps (ammo), and never seen changing outside a pickup (in_play: clocks,
    lists that also record other events). Items can also be lost (one item can replace another), so a save's item set is
    these bytes' current values, not a running best."""
    _, gained, _ = kinds(tally)
    drops = seen_dropping(tally)
    return sorted({int(b) for f in freezes for b in f if gained[int(b)] and not drops[int(b)]} - set(in_play))


def pickup_log(freezes, origin):
    """
    The bytes of the game's own lists of what was picked up, among what pickups raised (freezes): a pointer byte and
    the slots after it, filled in address order. A pickup appends an entry when it raises the pointer to a value v and
    every byte from where the log ended before (pointer + u) up to pointer + v, and not the byte after; u is where an
    earlier entry ended, or the pointer's value at the run's start (origin): a log grows from where it stood. (With u
    any value the byte was raised to, Metroid's items byte passed: tests/test_possessions.py.) A pointer is a byte with
    GAME.log_entries such entries; its log is every byte up to where it has pointed. Such a list spells the same
    possessions once per pickup order, so its bytes are no item bytes (possessions). Judged from the freezes alone,
    which are only added to, and entries only add up: a byte that left stays out.
    """
    raised = {}
    for freeze in freezes:
        for byte, value in freeze.items():
            raised.setdefault(byte, {}).setdefault(value, []).append(freeze)

    def filled(pointer, value, freeze):
        """How many bytes in a row the freeze raised, ending where the pointer now points (none: also the byte after)."""
        if pointer + value + 1 in freeze:
            return 0
        return next((k for k in range(value) if pointer + value - k not in freeze), value)

    def entries(pointer):
        """Where the log's entries ended, in order: each begins where the log stood or an earlier one ended."""
        stood = [int(origin[pointer])]
        for v, among in sorted(raised[pointer].items()):
            if any(v - max(filled(pointer, v, f) for f in among) <= u < v for u in stood):
                stood.append(v)
        return stood[1:]

    return {b for pointer, values in raised.items() if len(entries(pointer)) >= GAME.log_entries
            for b in range(pointer, pointer + max(values) + 1)}


def counter_step(values):
    """What one pickup adds to a byte that counts (room for missiles: 5, 10, 15; tanks: 1, 2, 3), from the values pickups
    raised it to: the smallest, when twice the smallest was raised too. Else 0: one value so far, or bits of one byte
    (16, then 17: the Morph Ball, then the Bombs with it). Places are folded by the step for good (15 stored as 10), so
    once set it must stay: no value raised above the smallest changes it, only one below every value raised before,
    which a count from nothing never has. A flag byte whose values are 1 and 2 (two items, bits 1 and 2) passes for a
    counter: the values alone can't tell them apart. What could: a counter is raised again and again along one route, a
    flag once; that needs each pickup's earlier pickups (the saves' parents), which the freezes don't hold."""
    step = min(values, default=0)
    return step if 2 * step in values else 0


def possessions(items, freezes, origin, doubling):
    """{byte: its counter step, or 0} of the item bytes items that say what a save owns: not a pickup log's (pickup_log).
    doubling: a counter gets its step, so it splits the map only when it doubles (places.owned); without, no byte has
    one. freezes: the run's and its parent runs'."""
    logged = pickup_log(freezes, origin)
    return {b: counter_step({f[b] for f in freezes if f.get(b)}) if doubling else 0 for b in items if b not in logged}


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


def kinds(tally):
    """(how often each byte changes per step, the gained ones, the spent ones)."""
    up, down = tally["up"], tally["down"]
    rate = (up + down) / tally["steps"]
    one_way = np.maximum(up, down) / np.maximum(up + down, 1)
    rooms = np.sum(list(tally["away"].values()), axis=0) if tally["away"] else np.zeros(len(up))
    seen = rooms >= GAME.min_rooms
    gained = seen & (rate <= GAME.rare) & (up > down) & (one_way >= GAME.one_way)  # items, tanks, capacity: go up and stay
    # Spendables (missiles, energy): spent in many small drops, refilled now and then. More is better, as with
    # items; hoarding only what goes up and stays had dropped missiles from the list, so saves at red doors held
    # none (the Nov 24 wall, again in gen5 and gen6; audit, Dec 4 ~11:00).
    small = tally["small"] / np.maximum(up + down, 1)
    # No cap on how often a spendable changes: a 10% cap, tuned on gen6 (energy 9.5%), shut energy out of every run
    # stuck on the first shaft (10.5-13%), whose top saves then held 1-8 energy (FINDINGS "Shaft autopsy").
    spent = seen & (down >= GAME.spent_ratio * up) & (up >= 1) & (small >= GAME.small_share)
    return rate, gained, spent
