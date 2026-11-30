"""Fingerprint of a run's archive, for exact before/after comparisons: python refcheck.py <run>"""
import hashlib, pickle, sys, zlib
import checkpoints
from pathlib import Path

saved = checkpoints.load_run(sys.argv[1])
digest = hashlib.sha256()
for state, place in zip(saved["states"], saved["places"]):
    digest.update(state)
    digest.update(repr(place).encode())
print(sys.argv[1], len(saved["states"]), "saves", digest.hexdigest()[:16])
