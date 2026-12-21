"""
Which memory bytes are worth hoarding (hoard_list, see GAME.holdings and keep.beats), learned from a tally of every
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
import functools
import sys

import numpy as np

import game


NOT_GEAR = "~"  # ends an item entry judged not gear (--gear-items, supplies.gear_test): hoarded, but in no item set


def entries(hoard_list):
    """A hoard list's entries ("byte", "byte:scale" or "byte&mask"), without their NOT_GEAR marks."""
    return [e.removesuffix(NOT_GEAR) for e in hoard_list.split(",") if e and e != "none"]


def not_gear(hoard_list):
    """The item entries a hoard list marks NOT_GEAR."""
    return frozenset(e.removesuffix(NOT_GEAR) for e in hoard_list.split(",") if e.endswith(NOT_GEAR))


def marked(hoard_list, not_gear):
    """hoard_list with the entries in not_gear marked NOT_GEAR."""
    return ",".join(e + NOT_GEAR if e in not_gear else e for e in entries(hoard_list)) or hoard_list


@functools.lru_cache(maxsize=8)
def scale_list(hoard_list):
    """Each entry's scale, in list order (duplicates kept): how supplies line up with a hoard list."""
    return tuple(float(scale or 1) for _, _, scale in (e.partition(":") for e in entries(hoard_list)))


def listed(hoard_list):
    """A hoard list's entries without their scales, as the texts supplies are keyed by."""
    return [e.partition(":")[0] for e in entries(hoard_list)]


def byte(entry):
    """The memory byte a hoard list entry reads."""
    return int(entry.partition("@")[0].partition(":")[0].partition("&")[0])


COUNTER = 255  # the mask of an item byte listed whole


def mask(entry):
    """The bits of its byte an entry reads: a held item bit reads as its bit's value, a whole byte up to 255."""
    return int(entry.partition(":")[0].partition("&")[2] or 255)


def item_entries(b, counter=False):
    """An item byte's entries. A set of bits (Metroid's beams) gets one "byte&bit" per bit, each held (bit) or not (0),
    so beats, which wants at least as much of every entry, compares item sets as sets. A counter (tanks, missile
    capacity) is one "byte&255", compared as a number."""
    return (f"{b}&{COUNTER}",) if counter else tuple(f"{b}&{1 << k}" for k in range(8))


def is_counter(tally, b):
    """Whether the run has seen byte b rise while clearing a bit (1 -> 2): a counter, not a set of bits (16 -> 17 -> 145)."""
    return tally is not None and tally.get("cleared", np.zeros(len(tally["up"]), np.int64))[int(b)] > 0


def item_listing(tally, items):
    """The entries listing gives the item bytes items (item_entries)."""
    return tuple(e for b in sorted(items) for e in item_entries(b, is_counter(tally, b)))


def items_listed(hoard_list):
    """The item bytes a hoard list lists."""
    return sorted({byte(e) for _, e in _item_entries(hoard_list)})


def item_entries_listed(hoard_list):
    """A hoard list's item entries, in list order."""
    return tuple(e for _, e in _item_entries(hoard_list))


@functools.lru_cache(maxsize=8)
def _item_entries(hoard_list):
    return tuple((k, e) for k, e in enumerate(entries(hoard_list)) if "&" in e)


@functools.lru_cache(maxsize=8)
def _gear_entries(hoard_list):
    left_out = not_gear(hoard_list)
    return tuple((k, e) for k, e in _item_entries(hoard_list) if e not in left_out)


def gear_entries_listed(hoard_list):
    """A hoard list's item entries that item sets are made of (items_held): those not marked NOT_GEAR."""
    return tuple(e for _, e in _gear_entries(hoard_list))


@functools.lru_cache(maxsize=8)
def spendable_entries(hoard_list):
    """(position, entry) of a hoard list's entries that aren't item or progress entries."""
    return tuple((k, e) for k, e in enumerate(entries(hoard_list)) if "&" not in e and PROGRESS not in e)


_item_sets = {}


def items_held(held, hoard_list):
    """The items a save holds (its supplies under hoard_list): (entry, value) of its gear entries (gear_entries_listed)
    that aren't 0."""
    found = frozenset((e, held[k]) for k, e in _gear_entries(hoard_list) if held[k])
    return _item_sets.setdefault(found, found)


def new_tally(origin):
    """origin: memory at the run's start. Plain data, so checkpoints load without this module."""
    origin = np.asarray(origin, np.uint8)
    return {"origin": origin.copy(), "up": np.zeros(len(origin), np.int64), "down": np.zeros(len(origin), np.int64),
            "small": np.zeros(len(origin), np.int64), "cleared": np.zeros(len(origin), np.int64), "steps": 0, "away": {}}


def count(tally, parent, child, room):
    """One kept save: child's memory, its parent's (None if unknown), and its room."""
    child = np.asarray(child)
    if parent is not None:
        # Only the bytes that changed count below, and few of memory's 10K do from a save to the next: each rule
        # reads those alone (every byte for every rule was 3.5% of a late run's main process).
        changed = np.flatnonzero(child != np.asarray(parent))
        now, was = child[changed], np.asarray(parent)[changed]
        up = now > was
        small = np.abs(now.astype(np.int16) - was) <= game.current().small
        tally.setdefault("cleared", np.zeros(len(child), np.int64))  # tallies made before Dec 11 lack it
        for name, counted in (("up", up), ("down", ~up), ("small", small), ("cleared", up & ((now & was) != was))):
            tally[name][changed[counted]] += 1
        tally["steps"] += 1
        tally.setdefault("refilled", {})  # tallies made before Dec 15 lack it
        refilled = tally["refilled"].get(room)
        topped_up = np.zeros(len(child), bool) if refilled is None else refilled.copy()
        topped_up[changed[up & small]] = True
        tally["refilled"][room] = topped_up
    away = tally["away"].get(room)
    tally["away"][room] = (child != tally["origin"]) if away is None else away | (child != tally["origin"])


# The progress entry (--fight-progress) is one entry for every room: "@" then "byte<room" or "byte>room" per room with a
# leader, joined by ";". A save reads its own room's byte, as how far it went there: down (<) or up (>); a save in a
# room without one holds 0 (placed). Saves only compete within a place, so one entry is enough: an entry per room made
# F2's supplies 528 wide (FINDINGS Dec 20, F2 slowdown).
PROGRESS = "@"


def room_key(room):
    return "_".join(map(str, room))


DOWN, UP, BOTH = range(3)  # per byte in a room's tally["runs"]: tries it moved there only down, only up, both ways


def count_runs(tally, runs):
    """A try's runs (explorers.Runs): in its start room, the bytes that moved at 2+ steps all one way, and those that
    moved both ways."""
    room, downs, ups, both = runs[:4]
    counts = tally.setdefault("runs", {}).setdefault(room, {})
    for way, found in ((DOWN, downs), (UP, ups), (BOTH, both)):
        for b in found:
            counts.setdefault(b, [0, 0, 0])[way] += 1


def room_leader(counts, excluded):
    """
    (byte, whether down is further) of the byte that went one way within the most tries in a room (counts: count_runs)
    and never otherwise there (no try saw it go the other way or both ways), alone on top and more than once; or None.
    A boss's health only goes down while his fight lasts, a hit at a time. In OR3-style tries in Kraid's screens, every
    byte that went one way in more tries than his HP also went both ways in some (FINDINGS Dec 20, fight progress).
    """
    def runs(b):
        down, up, both = counts[b]
        return 0 if both or (down and up) else down + up
    ranked = sorted(((runs(b), b) for b in counts if b not in excluded), reverse=True)[:2] + [(0, None)] * 2
    (best, b), (second, _) = ranked[0], ranked[1]
    return (b, counts[b][DOWN] > 0) if best > 1 and best > second else None


def judged_leader(tally, room, excluded):
    """room's room_leader among bytes not seen moving by themselves there (tally["idle"]: (room, byte))."""
    idle = {b for r, b in tally.get("idle", ()) if r == room}
    return room_leader(tally["runs"][room], set(excluded) | idle)


def room_progress(tally, room, excluded):
    """(byte, whether down is further) of room's judged_leader once seen still while nobody plays (tally["still"],
    judge_still); or None."""
    leader = judged_leader(tally, room, excluded)
    return None if leader is None or (room, leader[0]) not in tally.get("still", ()) else leader


def progress_entries(tally, excluded):
    """The progress entry the rooms' leaders give (room_progress), alone in a list; [] when no room has one."""
    leaders = {room_key(room): leader for room in (tally or {}).get("runs", {})
               if (leader := room_progress(tally, room, excluded)) is not None}
    if not leaders:
        return []
    return [PROGRESS + ";".join(f"{b}{'<' if down else '>'}{key}" for key, (b, down) in sorted(leaders.items()))]


def with_progress(hoard_list, tally, clocks):
    """hoard_list with the progress entry the tally gives now (progress_entries) in place of its own, last, where
    hoard_list (the function) puts it."""
    kept = supply_entries(hoard_list)
    return ",".join(kept + progress_entries(tally, {byte(e) for e in kept} | set(clocks)))


def folded(hoard_list):
    """hoard_list with a progress entry per room ("byte@<room", runs before Dec 20 ~13:00) as the one progress entry, for
    a run importing such a run's saves (go_explore.imported)."""
    per_room = [e for e in hoard_list.split(",") if PROGRESS in e and not e.startswith(PROGRESS)]
    if not per_room:
        return hoard_list
    specs = sorted((way_room[1:], f"{b}{way_room[0]}{way_room[1:]}") for b, _, way_room in (e.partition(PROGRESS) for e in per_room))
    return ",".join([e for e in hoard_list.split(",") if PROGRESS not in e] + [PROGRESS + ";".join(spec for _, spec in specs)])


def supply_entries(hoard_list):
    """A hoard list's entries but its progress entry: each reads one byte."""
    return [e for e in entries(hoard_list) if PROGRESS not in e]


def unjudged(tally, excluded):
    """(room, byte) of each room's judged_leader not yet seen still or moving by itself (judge_still)."""
    rooms = (tally or {}).get("runs", {})
    leaders = ((room, judged_leader(tally, room, excluded)) for room in rooms)
    return [(room, leader[0]) for room, leader in leaders if leader is not None and (room, leader[0]) not in tally.get("still", ())]


def judge_still(tally, room, b, moves_by_itself):
    """Notes whether byte b moves by itself in room (moves_by_itself: a bool)."""
    tally.setdefault("idle" if moves_by_itself else "still", set()).add((room, b))


def progress_moved(tally, hoard_list, room, clocks):
    """Whether room's progress (room_progress), or its leader still to be judged (unjudged), isn't what hoard_list
    lists for it: worth relearning at once."""
    if room not in tally.get("runs", {}):
        return False
    excluded = {byte(e) for e in supply_entries(hoard_list)} | set(clocks)
    leader = judged_leader(tally, room, excluded)
    return progress_map(hoard_list).get(room_key(room)) != room_progress(tally, room, excluded) or (
        leader is not None and (room, leader[0]) not in tally.get("still", ()))


@functools.lru_cache(maxsize=8)
def _progress(hoard_list):
    """(position, {room key: (byte, whether down is further)}) of a hoard list's progress entry; None: it has none."""
    found = [(k, e) for k, e in enumerate(entries(hoard_list)) if PROGRESS in e]
    if not found:
        return None
    if len(found) > 1 or not found[0][1].startswith(PROGRESS):
        raise SystemExit(f"hoard list with a progress entry per room (code before Dec 20 ~13:00): {found[:2]}...; resume or "
                         f"fork its run with its pinned commit")
    (k, entry), = found
    leaders = {}
    for spec in entry.removeprefix(PROGRESS).split(";"):
        at = min(spec.index(c) for c in "<>" if c in spec)
        leaders[spec[at + 1:]] = (int(spec[:at]), spec[at] == "<")
    return k, leaders


def progress_listed(hoard_list):
    """The position of a hoard list's progress entry, alone in a tuple; () when it has none."""
    progress = _progress(hoard_list)
    return () if progress is None else (progress[0],)


def progress_map(hoard_list):
    """{room key: (byte, whether down is further)} of a hoard list's progress entry."""
    progress = _progress(hoard_list)
    return {} if progress is None else progress[1]


def placed(held, memory, room, hoard_list):
    """A save's supplies as read from memory (GAME.holdings, which reads 0 for the progress entry) at a place in room
    (places.room_of; None: no room), its progress entry made how far its room's byte went (more is further), or 0 in a
    room without one."""
    progress = _progress(hoard_list)
    if progress is None:
        return held
    k, leaders = progress
    leader = None if room is None else leaders.get(room_key(room))
    held = list(held)
    held[k] = 0 if leader is None else float(255 - memory[leader[0]] if leader[1] else memory[leader[0]])
    return tuple(held)


def learn(tally, keep, refill, junk=()):
    """hoard_list entries for the qualifying bytes, ascending: things gained (up and staying) and things spent (more
    is better for both; bytes that only go down, mostly object slots, aren't listed). keep (ints): bytes listed
    whatever the tally says, and preferred within a group that moved together (the run acquired them: see acquired).
    junk (ints): spendables judged not worth hoarding (supplies.Verdicts)."""
    if tally is None or not tally["steps"]:
        return tuple(str(b) for b in sorted(keep))
    _, gained, spent = byte_roles(tally)
    spent = spent & refilled(tally) if refill else spent
    up, down = tally["up"], tally["down"]
    # With the refill prior, a byte that goes up and stays counts only if a pickup raised it (keep: acquired): history
    # flags (doors opened, rooms cleared) go up and stay too, and blocked keep.beats in C1 (FINDINGS Dec 15).
    qualifies = spent if refill else gained | spent
    # Bytes that changed the same number of times each way in the same rooms moved together (324 of 339 in a 3M-frame
    # run: the switch from title screen to play): one of them says what all do, and the rest only slow every compare.
    masks = np.array(list(tally["away"].values())) if tally["away"] else np.zeros((0, len(up)), bool)
    groups = {}
    for b in np.flatnonzero(qualifies):
        groups.setdefault((int(up[b]), int(down[b]), masks[:, b].tobytes()), []).append(int(b))
    # A junk byte's group goes whole: its twin would otherwise stand for it unjudged (audit Dec 16).
    chosen = {next((b for b in group if b in keep), group[0]) for group in groups.values() if not set(group) & set(junk)} | (set(keep) - set(junk))
    return tuple(str(b) for b in sorted(chosen))


def holdings_blob(held, hoard_list):
    """A save's supplies (GAME.holdings, under hoard list hoard_list) as stored: the memory values as bytes, one
    each, when every one is a whole number 0-255 (always, so far: float64 made supplies 75% of gen16's 22 GB of saves),
    else float64 each."""
    scale = scale_list(hoard_list)
    assert len(held) == len(scale), f"{len(held)} supplies under a hoard list of {len(scale)} entries"
    values = np.asarray(held, float) * np.array(scale)
    whole = np.rint(values)
    if len(values) and np.all(whole == values) and np.all((whole >= 0) & (whole <= 255)):
        return whole.astype(np.uint8).tobytes()
    return np.asarray(held, "<f8").tobytes()


def stored_holdings(blob, hoard_list):
    """A save's supplies from their stored blob (holdings_blob), either form: one byte per entry (memory values, divided
    by the entries' scales) or float64 per entry (rows written before Dec 6)."""
    if not blob:
        return ()
    scale = scale_list(hoard_list)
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


def shared_bytes():
    """The bytes of the supplies tuples shared keeps (the floats in them are shared too)."""
    return sum(map(sys.getsizeof, _shared))


def holdings_by_byte(hoard_list, blob):
    """{byte: amount} of a save's stored supplies (GAME.holdings) under the hoard list hoard_list."""
    return dict(zip(listed(hoard_list), stored_holdings(blob, hoard_list)))


def hoard_list(tally, freezes, items, refill, junk=(), clocks=None):
    """The hoard list (hoard_list) from the tally, keeping what the run's pickups gave (acquired) and its item bytes
    (items, see item_entries). refill: see kinds. clocks: with --fight-progress, the bytes progress_entries leaves out
    besides the listed ones; None: no progress entries."""
    listed = [e for b in learn(tally, acquired(tally, freezes) | set(items), refill, junk)
              for e in (item_entries(b, is_counter(tally, b)) if int(b) in items else (b,))]
    if clocks is not None:
        listed += progress_entries(tally, {byte(e) for e in listed} | set(clocks))
    return ",".join(listed)


def seen_dropping(tally):
    """Bytes the run has seen drop in small steps (nearly all changes small), like ammo; byte_roles()'s
    spent kind also wants them dropping far more often than rising. An existence test: missiles refilled about as often as spent flickered in and out of a drops-versus-rises ratio test."""
    small = tally["small"] / np.maximum(tally["up"] + tally["down"], 1)
    return (tally["down"] > 0) & (small >= game.current().small_share)


def freezes_by_save(rows):
    """{(row, at frames): {byte: value}} of acquisitions [(row, at frames, byte, value)]: what one freeze raised at one save."""
    grouped = {}
    for row, at, byte, value in rows:
        grouped.setdefault((row, at), {})[byte] = value
    return grouped


def acquired(tally, freezes):
    """Of the bytes the run's acquisitions raised ({byte: value} per freeze), those to keep hoarded for good: of the
    gained kind. Screen and timer bytes a fresh worker saw rise aren't."""
    _, gained, _ = byte_roles(tally)
    return {int(b) for f in freezes for b in f if gained[int(b)]}


def item_bytes(tally, freezes, in_play=()):
    """The bytes that say which items a save holds: raised in a pickup's freeze (freezes, as acquired), of the
    gained kind, not seen dropping in small steps (ammo), and never seen changing outside a pickup (in_play: clocks,
    lists that also record other events). Items can also be lost (one item can replace another), so a save's item set is
    these bytes' current values, not a running best. Saves in one room are enough: the freeze vouches for an item, as
    nothing does for a supply (game.min_rooms), and the keep rule can't tell an unlisted item's holders from non-holders,
    so they lost and a 2-room test kept the Morph Ball unlisted for up to 417M frames (FINDINGS, start item trap)."""
    _, gained, _ = byte_roles(tally, min_rooms=1)
    drops = seen_dropping(tally)
    return sorted({int(b) for f in freezes for b in f if gained[int(b)] and not drops[int(b)]} - set(in_play))


def why_not_listed(tally, byte):
    """Why learn leaves byte out, for the log: its counts against each test, and the bytes it moved together with."""
    up, down, small = int(tally["up"][byte]), int(tally["down"][byte]), int(tally["small"][byte])
    rate, gained, spent = byte_roles(tally)
    rooms = sum(bool(m[byte]) for m in tally["away"].values())
    masks = np.array(list(tally["away"].values())) if tally["away"] else np.zeros((0, len(tally["up"])), bool)
    twins = [int(b) for b in np.flatnonzero((tally["up"] == up) & (tally["down"] == down) & (gained | spent))
             if b != byte and np.array_equal(masks[:, b], masks[:, byte])]
    return {"byte": byte, "up": up, "down": down, "small share": round(small / max(up + down, 1), 4), "rate": float(rate[byte]),
            "rooms": rooms, "gained": bool(gained[byte]), "spent": bool(spent[byte]), "moved with": twins}


# A resource is topped up in small steps in most rooms where saves hold it (late in R3/R4: energy, missiles 0.74-0.87;
# every other spent byte at most 0.14, so any share from 0.2 to 0.5 lists the same; missiles were 0.32 an hour into R1).
REFILLED_SHARE = 0.2


def byte_roles(tally, min_rooms=None):
    """(how often each byte changes per step, the gained ones, the spent ones). min_rooms: overrides the game's."""
    up, down = tally["up"], tally["down"]
    rate = (up + down) / tally["steps"]
    one_way = np.maximum(up, down) / np.maximum(up + down, 1)
    rooms = np.sum(list(tally["away"].values()), axis=0) if tally["away"] else np.zeros(len(up))
    profile = game.current()
    seen = rooms >= (profile.min_rooms if min_rooms is None else min_rooms)
    gained = seen & (rate <= profile.rare) & (up > down) & (one_way >= profile.one_way)  # items, tanks, capacity: go up and stay
    # Spendables (missiles, energy): spent in many small drops, refilled now and then. More is better, as with
    # items; hoarding only what goes up and stays had dropped missiles from the list, so saves at red doors held
    # none (the Nov 24 wall, again in gen5 and gen6; audit, Dec 4 ~11:00).
    small = tally["small"] / np.maximum(up + down, 1)
    # No cap on how often a spendable changes: a 10% cap, tuned on gen6 (energy 9.5%), shut energy out of every run
    # stuck on the first shaft (10.5-13%), whose top saves then held 1-8 energy (FINDINGS "Shaft autopsy").
    spent = seen & (down >= profile.spent_ratio * up) & (up >= 1) & (small >= profile.small_share)
    return rate, gained, spent


def refilled(tally):
    """The bytes topped up in small steps in REFILLED_SHARE of the rooms where saves held them (--refill-prior: a resource
    is topped up wherever it's held; junk that passes kinds' tests rarely is)."""
    if "refilled" not in tally:  # counted only since Dec 15: an older run's resources would all fail and leave the list
        raise SystemExit("--refill-prior: this run's tally predates refill counting; run it without the flag")
    rooms = np.sum(list(tally["away"].values()), axis=0) if tally["away"] else np.zeros(len(tally["up"]))
    refilled = tally["refilled"]
    held_and_refilled = (np.sum([refilled[r] & m for r, m in tally["away"].items() if r in refilled], axis=0)
                         if refilled else np.zeros(len(tally["up"])))
    return held_and_refilled >= REFILLED_SHARE * rooms  # counted only in rooms where it's held: a share, never > 1
