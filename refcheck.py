"""
Fingerprint of a run's archive, for exact before/after comparisons. With no run named, makes the reference run refA
and checks it against REFERENCE: a change that shouldn't alter what the explorer does must leave it unchanged.

Usage: python refcheck.py           (runs refA, ~2 minutes, and checks it)
       python refcheck.py <run>     (prints that run's fingerprint)
"""
import hashlib
import os
import subprocess
import sys

import checkpoints

# Changes on purpose only, with the reason: 2026-12-02, saves became rows that are only added (a better visit is a new
# row, the beaten one retired), so the archive keeps retired rows: 177 saves bb7934959738c76a -> 673 d68b5738486c2de9.
# 2026-12-03, the reference run uses the full run's proven settings (about to become built in): -> 295 3c799215cd97dc4f.
REFERENCE = "295 saves 3c799215cd97dc4f"
REFERENCE_RUN = ("refA --minutes 5 --segments 300 --seed 3 --start-state cache/col11-bottom.state --workers 1 --turbo "
                 "--keep-more 4217,263 --repeat-probability 0.99 --repeat-spread 0.09 --novel-values --style-mutation 0.3 "
                 "--long-try-share 0.1 --room-rarity --room-rarity-rate 0.05 --kind-shares --supersede-records "
                 "--measure-momentum 2 --novelty 1 --keep-saves 1000000 --no-stop-at-game-over --productivity 1 "
                 "--dominated-weight 0.1 --start-when-idle --learn-shares 0.05 --prefetch 2").split()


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
    subprocess.run(["python", "-u", "go_explore.py", *REFERENCE_RUN], check=True, capture_output=True, env={**os.environ, "PYTHONHASHSEED": "0"})
    found = fingerprint("refA")
    print(f"refA {found}: {'unchanged' if found == REFERENCE else 'CHANGED (expected ' + REFERENCE + ')'}")
    sys.exit(found != REFERENCE)
