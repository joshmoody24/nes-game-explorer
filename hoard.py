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
PROVEN = "+"  # ends a spendable entry judged a supply beyond doubt (--proven-health, supplies.Evidence): it comes first in a save's health


def entries(hoard_list):
    """A hoard list's entries ("byte", "byte:scale" or "byte&mask"), without their marks."""
    return [e.rstrip(NOT_GEAR + PROVEN) for e in hoard_list.split(",") if e and e != "none"]


def not_gear(hoard_list):
    """The item entries a hoard list marks NOT_GEAR."""
    return frozenset(e.removesuffix(NOT_GEAR) for e in hoard_list.split(",") if e.endswith(NOT_GEAR))


def marked(hoard_list, chosen, mark=NOT_GEAR):
    """hoard_list with mark on the entries in chosen and on no others."""
    return ",".join((plain := e.removesuffix(mark)) + mark * (plain in chosen) for e in hoard_list.split(","))


@functools.lru_cache(maxsize=8)
def scale_list(hoard_list):
    """Each entry's scale, in list order (duplicates kept): how supplies line up with a hoard list."""
    return tuple(float(scale or 1) for _, _, scale in (e.partition(":") for e in entries(hoard_list)))


def listed(hoard_list):
    """A hoard list's entries without their scales, as the texts supplies are keyed by."""
    return [e.partition(":")[0] for e in entries(hoard_list)]


def byte(entry):
    """The memory byte a hoard list entry reads."""
    return int(entry.partition(":")[0].partition("&")[0])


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


def who_is_who(hoard_list):
    """What a hoard list says keys and strength are made of (room_map.py): its gear entries and its proven supplies."""
    return gear_entries_listed(hoard_list), [e for _, e in proven_entries(hoard_list)]


@functools.lru_cache(maxsize=8)
def spendable_entries(hoard_list):
    """(position, entry) of a hoard list's entries that aren't item entries."""
    return tuple((k, e) for k, e in enumerate(entries(hoard_list)) if "&" not in e)


@functools.lru_cache(maxsize=8)
def proven_entries(hoard_list):
    """The spendable_entries marked PROVEN."""
    return tuple((k, e) for k, e in spendable_entries(hoard_list) if f"{e}{PROVEN}" in hoard_list.split(","))


def read_anew(old_list, hoard_list):
    """hoard_list's entries that every live save's state is read for when it follows old_list: those it adds, and the supplies newly
    proven (what a dying save shows of one doesn't count: go_explore.adopt_hoarded)."""
    before, was_proven = set(entries(old_list)), {e for _, e in proven_entries(old_list)}
    now_proven = {e for _, e in proven_entries(hoard_list)}
    return [e for e in entries(hoard_list) if e not in before or e in now_proven - was_proven]


def supplies_held(held, hoard_list):
    """(entry, amount) of a save's proven supplies (proven_entries)."""
    return tuple((e, held[k]) for k, e in proven_entries(hoard_list))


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


def learn(tally, keep, refill, junk=(), spent_ratio=None):
    """hoard_list entries for the qualifying bytes, ascending: things gained (up and staying) and things spent (more
    is better for both; bytes that only go down, mostly object slots, aren't listed). keep (ints): bytes listed
    whatever the tally says, and preferred within a group that moved together (the run acquired them: see acquired).
    junk (ints): spendables judged not worth hoarding (supplies.Evidence). spent_ratio: overrides the game's."""
    if tally is None or not tally["steps"]:
        return tuple(str(b) for b in sorted(keep))
    _, gained, spent = byte_roles(tally, spent_ratio=spent_ratio)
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


def hoard_list(tally, freezes, items, refill, junk=(), proven=None):
    """The hoard list (hoard_list) from the tally, keeping what the run's pickups gave (acquired) and its item bytes
    (items, see item_entries). refill, junk: see learn. proven (--proven-stays): supplies whatever their counts; one neither
    proven nor junk is listed while it was spent more often than refilled."""
    return ",".join(e for b in learn(tally, acquired(tally, freezes) | set(items) | set(proven or ()), refill, junk, None if proven is None else 1)
                    for e in (item_entries(b, is_counter(tally, b)) if int(b) in items else (b,)))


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


def byte_roles(tally, min_rooms=None, spent_ratio=None):
    """(how often each byte changes per step, the gained ones, the spent ones). min_rooms, spent_ratio: override the game's."""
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
    spent = seen & (down >= (profile.spent_ratio if spent_ratio is None else spent_ratio) * up) & (up >= 1) & (small >= profile.small_share)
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
