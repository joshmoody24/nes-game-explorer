"""
Places from a learned "fewest moves apart" distance on screenshots (FINDINGS 2026-12-03). A small network maps the
drawn picture (every 8th pixel each way) to a vector whose distances approximate how many moves apart two moments are;
a place is a grid cell of that vector's top principal directions.

Model file (.npz): w0, b0, w1, b1, ... (the network, gelu between layers), mean and directions (principal directions of
its outputs on the training data), cell (grid cell width, in its log-steps units). A model with ram_keep and ram_mode
reads system RAM instead of the picture: each kept byte's value and whether it differs from its usual value.
Settings.place_scheme "learned:<model file>".
"""
import functools

import numpy as np


@functools.cache
def reads_ram(path):
    return "ram_keep" in np.load(path).files


@functools.cache
def ram_bytes(path):
    data = np.load(path)
    return data["ram_keep"], data["ram_mode"]


@functools.cache
def model(path):
    data = np.load(path)
    # float32 throughout: numpy would otherwise do these per-step multiplies in float64, at half the speed
    layers = [(data[f"w{n}"].astype(np.float32), data[f"b{n}"].astype(np.float32)) for n in range(len([k for k in data.files if k.startswith("w")]))]
    return layers, data["mean"].astype(np.float32), data["directions"].astype(np.float32), float(data["cell"])


def gelu(x):
    return 0.5 * x * (1 + np.tanh(0.7978845608 * (x + 0.044715 * x ** 3)))


def embed(gray, path):
    """gray: Emulator.gray() (brightness 0-1, every 4th pixel); the network saw it as uint8, every 2nd of those."""
    layers, _, _, _ = model(path)
    h = (gray * 255).astype(np.uint8)[::2, ::2].reshape(-1).astype(np.float32) / np.float32(255)
    for w, b in layers[:-1]:
        h = gelu(h @ w + b)
    return h @ layers[-1][0] + layers[-1][1]


_recent = {}  # per worker process: picture bytes -> place. Tries from one save replay the same first pictures, and
# standing still repeats a picture; looking it up is ~100x cheaper than running the network.
RECENT = 50_000


def ram_place(memory, path):
    """The place of a moment from its system RAM (memory: Emulator.memory, a uint8 array)."""
    keep, mode = ram_bytes(path)
    raw = memory[keep]
    h = np.concatenate([raw, np.where(raw != mode, 255, 0)]).astype(np.float32) / np.float32(255)
    layers, mean, directions, cell = model(path)
    for w, b in layers[:-1]:
        h = gelu(h @ w + b)
    z = h @ layers[-1][0] + layers[-1][1]
    return ("learned",) + tuple(int(v) for v in np.floor((z - mean) @ directions.T / cell))


def place(gray, path):
    key = (gray * 255).astype(np.uint8)[::2, ::2].tobytes()
    if key not in _recent:
        if len(_recent) >= RECENT:
            _recent.clear()
        _, mean, directions, cell = model(path)
        _recent[key] = ("learned",) + tuple(int(v) for v in np.floor((embed(gray, path) - mean) @ directions.T / cell))
    return _recent[key]
