"""
Fingerprint of a run's archive, for exact before/after comparisons. With no run named, makes the reference run refA
and checks it against REFERENCE: a change that shouldn't alter what the explorer does must leave it unchanged.

Usage: python refcheck.py           (runs refA, ~2 minutes, and checks it)
       python refcheck.py <run>     (prints that run's fingerprint)
"""
import hashlib
import os
import subprocess
import tempfile
import sys

import checkpoints
import facts
import states

# Changes on purpose only, with the reason: 2026-12-02, saves became rows that are only added (a better visit is a new
# row, the beaten one retired), so the archive keeps retired rows: 177 saves bb7934959738c76a -> 673 d68b5738486c2de9.
# 2026-12-03, the reference run uses the full run's proven settings (since built in): -> 295 3c799215cd97dc4f.
# 2026-12-03, generic places became the defaults (Josh: hand places aren't the truth); no --keep-more: -> 508 a1edba51e2b4f3d5.
# 2026-12-03 night, hoarded bytes are learned from the run (sampled pairs, a list that only grows, kept across
# resumes): -> 744 dc46194d078060a4.
# 2026-12-03 late night, grid places carry their screen again (room order and focus counted 16 px cells as rooms):
# -> 744 982a085715a9133c (same saves, places spelled with the screen).
# 2026-12-03 late night, hoarded bytes learned from a tally of every kept save (hoard.count): -> 508 c7bcb193d7739f16.
REFERENCE = "590 saves 4dc6d22437a41c84"  # Dec 4: depth-first is the default (MILESTONES)
REFERENCE_RUN = "refA --minutes 5 --segments 300 --seed 3 --start-state cache/col11-bottom.state --workers 1".split()


def fingerprint(run):
    saved = checkpoints.load_run(run)
    digest = hashlib.sha256()
    for state, place in zip(saved["states"], saved["places"]):
        digest.update(state)
        digest.update(repr(place).encode())
    return f"{len(saved['states'])} saves {digest.hexdigest()[:16]}"


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(sys.argv[1], fingerprint(sys.argv[1]))
        sys.exit()
    subprocess.run(["rm", "-rf", "runs/refA"], check=True)
    with tempfile.TemporaryDirectory() as scratch:
        subprocess.run(["python", "-u", "go_explore.py", *REFERENCE_RUN], check=True, capture_output=True,
                       env={**os.environ, "PYTHONHASHSEED": "0", "EXPLORER_FACTS": f"{scratch}/facts.sqlite"})
        states.use(facts.connect(f"{scratch}/facts.sqlite"))  # the dictionaries its states are packed with
        found = fingerprint("refA")
    print(f"refA {found}: {'unchanged' if found == REFERENCE else 'CHANGED (expected ' + REFERENCE + ')'}")
    sys.exit(found != REFERENCE)
