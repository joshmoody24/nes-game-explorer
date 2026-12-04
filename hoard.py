"""
Which memory bytes are worth hoarding (keep_more, see explorers.supplies and beats), learned from the archive's saves:
a view, recomputed as the run goes. A byte qualifies when it changes on few parent -> child steps, mostly one way, and
its unusual value is carried by saves in several screens. Items qualify; an object slot's value seen in one room
doesn't. Junk that slips through costs little: a spot keeps the extra saves no other beats on every count (FINDINGS
"Keep-more instead of place splitting").
"""
import numpy as np

RARE = 0.01  # changes on at most this share of parent -> child steps
ONE_WAY = 0.9  # at least this share of its changes go the same way
MIN_CHANGES = 2
SAMPLE = 10_000  # parent -> child pairs read per relearn: reading every save slowed a 36K-save run from 257K to 145K fps
MIN_SCREENS = 2  # 3 missed the Morph Ball in a run stalled before it, whose holders span 2 screens


def learn(memories, parents, screens):
    """memories: (saves, bytes) array; parents: each save's parent row in it, or -1; screens: each save's screen (None if unknown).
    Returns keep_more entries for the qualifying bytes, ascending."""
    child = np.flatnonzero(parents >= 0)
    if len(child) == 0:
        return ()
    before, after = memories[parents[child]], memories[child]
    up, down = (after > before).sum(0), (after < before).sum(0)
    rate = (up + down) / len(child)
    one_way = np.maximum(up, down) / np.maximum(up + down, 1)
    candidates = np.flatnonzero((up + down >= MIN_CHANGES) & (rate <= RARE) & (one_way >= ONE_WAY))
    usual = np.array([np.bincount(memories[:, b]).argmax() for b in candidates], dtype=memories.dtype)
    ids = {}
    screen_ids = np.array([-1 if s is None else ids.setdefault(s, len(ids)) for s in screens])
    spread = [len(np.unique(screen_ids[(memories[:, b] != u) & (screen_ids >= 0)])) for b, u in zip(candidates, usual)]
    # A byte that mostly goes down counts negated (keep_more's "index:scale"), so more is better either way.
    return tuple(f"{b}:-1" if down[b] > up[b] else str(b) for b, s in zip(candidates, spread) if s >= MIN_SCREENS)


def grown(current, learned):
    """current's keep_more entries, then learned's for bytes not in it yet: the list only grows, so a byte learned once
    (an item picked up many chunks ago, whose change no recent save shows) stays, and every stored supplies tuple is a
    prefix of the current list's."""
    entries = [e for e in current.split(",") if e]
    have = {e.partition(":")[0] for e in entries}
    return ",".join(entries + [e for e in learned if e.partition(":")[0] not in have])
