"""
Fingerprint of a run's archive, for exact before/after comparisons. With no run named, makes the reference runs and
checks them against REFERENCES: a change that shouldn't alter what the explorer does must leave them unchanged.

Usage: python refcheck.py              (all three reference runs, ~7 minutes)
       python refcheck.py refA         (the short one alone, seconds: it learns no hoard list)
       python refcheck.py <run id>     (prints that facts run's fingerprint)
"""
import hashlib
import os
import subprocess
import tempfile
import sys

import facts
import states
from tiny.play import play

# Changes on purpose only, with the reason: 2026-12-02, saves became rows that are only added (a better visit is a new
# row, the beaten one retired), so the archive keeps retired rows: 177 saves bb7934959738c76a -> 673 d68b5738486c2de9.
# 2026-12-03, the reference run uses the full run's proven settings (since built in): -> 295 3c799215cd97dc4f.
# 2026-12-03, generic places became the defaults (Josh: hand places aren't the truth); no --keep-more: -> 508 a1edba51e2b4f3d5.
# 2026-12-03 night, hoarded bytes are learned from the run (sampled pairs, a list that only grows, kept across
# resumes): -> 744 dc46194d078060a4.
# 2026-12-03 late night, grid places carry their screen again (room order and focus counted 16 px cells as rooms):
# -> 744 982a085715a9133c (same saves, places spelled with the screen).
# 2026-12-03 late night, hoarded bytes learned from a tally of every kept save (hoard.count): -> 508 c7bcb193d7739f16.
# 2026-12-07: workers key places by value; hash() collided cells -1 and -2 (Josh accepted): -> 404 d358cedbd898fe8d.
# 2026-12-07: places carry their item set; the same 404 saves, places spelled with ("items",): -> 404 8c716ba69c62eeab.
# 2026-12-11, one choice rule: the push front draws by the archive's weights instead of least-tried first: -> 215 cb99502709b5cca1.
# 2026-12-11, items are held, not part of the place; new = a spot not yet seen with this item set: -> 215 9d6fd54362d6657a
# (the same 215 saves, places spelled without ("items",); refA picks up no item).
# 2026-12-15, places were 64 px blocks by default (Josh: "64px seems like a good default"): -> 157 bf83ac4c27f976e3;
# back to 16 px the same night (64 px reached 15 rooms vs 42 in 85M frames: the climb's small steps weren't kept).
# 2026-12-17, --quiet-records built in: -> 720 1ae2d9b7e91e2c30, the same as the code before with --quiet-records on.
# 2026-12-19, one save per line of item sets at a place (keep.NESTED_ITEMS) and no record saves built in (Josh: OR3 killed
# Ridley ~4x faster with --one-per-place --no-records): -> 652 171e2dd6c47a11bf.
# 2026-12-20, the learned value retired for the young-places rank built into choice (Josh): -> 818 b089bcf7407fd5c1, the
# same as the code before with --prefer-young (with or without --value-off: refA's 300 tries end before the value's first fit).
# 2026-12-23, a higher item counter is more items (keep.HIGHER_COUNTERS, Josh: main threw away its Ridley kills): refB 26048 saves
# c2ad55ac05279548, 6 hoard lists bd28dba87c1e7eff -> below. With keep.RULE set back to NESTED_ITEMS this code gives the old ones.
REFERENCES = {
    "refA": ("--minutes 5 --segments 300 --seed 3 --start-state cache/col11-bottom.state --workers 1", "818 saves b089bcf7407fd5c1"),
    # refA ends before its first hoard list, so a change to counting, judging or listing supplies passed as "unchanged"
    # (Dec 22). This one learns several, and judges.
    "refB": ("--minutes 60 --segments 12000 --seed 3 --start-state cache/col11-bottom.state --workers 1", "25550 saves eae53b3714891428, 6 hoard lists c3b0686e25a9bef4"),
    # The tiny game (tiny/) from power-on in eight chunks, with the switches of the power-on runs and few saves at most: neither run above dreams. Dreams name both bosses, one is
    # killed, and full archives are trimmed. The commit whose form of --dream was the first to kill both of Metroid's bosses (5f010595) plays it just so. Needs no ROM but our own.
    "refC": ("--dream --item-age --proven-health --odd-tries --keep-saves 1500", "32894 saves dba72e10cb5bae18, 10 hoard lists 517a73fab09005ec, 12 dreams df0085d90a130ae9"),
}
LITTLE_GAME = {"seed": 5, "most": 8e6, "chunk": 1e6, "workers": 1, "knobs": {"BOSS_HEALTH": 3}}  # refC's: one worker, whose finds always come in the same order


def fingerprint(connection, run):
    """Every save in the order found: its place and its state (none once retired)."""
    digest = hashlib.sha256()
    count = 0
    facts.unpacked(connection, run, "saves", ("row", "place"))
    for place, state in connection.execute("SELECT s.place, st.state FROM saves s LEFT JOIN states st ON st.run = s.run AND st.row = s.row "
                                           "WHERE s.run = ? ORDER BY s.row", (run,)):
        digest.update(states.unpack(state) if state else b"")
        digest.update(place.encode())
        count += 1
    return f"{count} saves {digest.hexdigest()[:16]}"


def lists_learned(connection, run):
    """The hoard lists the run learned, in order: what counting and judging its supplies came to."""
    lists = [listed for listed, in connection.execute("SELECT list FROM hoardings WHERE run = ? ORDER BY id", (run,))]
    return f"{len(lists)} hoard lists {hashlib.sha256(repr(lists).encode()).hexdigest()[:16]}"


def dreamt(connection, run):
    """What the run's dreams found and cost, in order."""
    rows = connection.execute("SELECT chunk, at_frames, room, tried, found, frames FROM dreams WHERE run = ? ORDER BY rowid", (run,)).fetchall()
    return f"{len(rows)} dreams {hashlib.sha256(repr(rows).encode()).hexdigest()[:16]}"


SAYS = {"refA": (fingerprint,), "refB": (fingerprint, lists_learned), "refC": (fingerprint, lists_learned, dreamt)}


def played(name, folder):
    """Makes the reference run name of Metroid: its facts."""
    subprocess.run(["rm", "-rf", f"runs/{name}"], check=True)
    subprocess.run(["python", "-u", "go_explore.py", name, *REFERENCES[name][0].split()], check=True, capture_output=True,
                   env={**os.environ, "PYTHONHASHSEED": "0", "EXPLORER_FACTS": f"{folder}/facts.sqlite"})
    return f"{folder}/facts.sqlite"


def little_game(folder, kill=False):
    """Plays refC from power-on, chunk after chunk: what tiny.play.play says of it. kill: its third chunk is killed on the way and played again."""
    return play(f"{folder}/run", **LITTLE_GAME, flags=REFERENCES["refC"][0].split(), kill=kill)


def said(name, database):
    """What the reference run name in database comes to."""
    connection = facts.connect(database)
    states.use(connection)  # the dictionaries its states are packed with
    return ", ".join(says(connection, 1) for says in SAYS[name])


def check(name):
    """Makes the reference run name and says whether it is as it was."""
    expected = REFERENCES[name][1]
    with tempfile.TemporaryDirectory() as scratch:
        found = said(name, little_game(scratch)["facts"] if name == "refC" else played(name, scratch))
    print(f"{name} {found}: {'unchanged' if found == expected else 'CHANGED (expected ' + expected + ')'}", flush=True)
    return found == expected


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] not in REFERENCES:
        print(sys.argv[1], fingerprint(facts.reader(), int(sys.argv[1])))
        sys.exit()
    sys.exit(not all([check(name) for name in sys.argv[1:] or REFERENCES]))
