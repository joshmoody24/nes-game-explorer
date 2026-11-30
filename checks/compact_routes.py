"""Rebuild a checkpoint's routes so saves share every common beginning (routes.compact), in place.
Usage: python -m checks.compact_routes <run>"""
import sys
from pathlib import Path
import pickle
import checkpoints, routes

path = Path("runs") / sys.argv[1] / "checkpoint.pkl.z"
with open(path, "rb") as file:
    saved = pickle.load(checkpoints._Inflating(file))  # states stay compressed
before = sum(map(len, saved.get("route_tail", []))) or sum(len(p) for p in saved["paths"] if p is not None)
compacted = routes.compact(saved)
print(f"{sys.argv[1]}: route bytes {before / 1e9:.2f} GB -> {sum(map(len, compacted['route_tail'])) / 1e9:.3f} GB", flush=True)
checkpoints.save(path, compacted)
