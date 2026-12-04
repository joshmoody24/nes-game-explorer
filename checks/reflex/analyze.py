"""
Is there a reflex in the good tries? From reflex.py's tries of one rung: whether the button held depends on the
situation more in good tries than in others (mutual information, against random sets of tries of the same size), which
situation -> button rules good tries show beyond their overall button odds, and odds tables for reflex.py to test.
Usage: python -m checks.reflex.analyze <tries.npz> <table prefix>
  writes <prefix>-flat.npy (good tries' button odds, the same in every situation) and <prefix>-reflex.npy (good
  tries' button odds per situation, pulled toward the flat odds where a situation has few steps)
"""
import sys

import numpy as np

from checks.reflex.reflex import SITUATIONS, situation_name
from controls import actions, pickable
from emulator import BUTTONS, TURBO

PRIOR_STEPS = 50  # a situation's odds move off the flat odds once its good steps outnumber this (~ two holds)
NULL_DRAWS = 200
BUTTONS_PICKED = [b & ~TURBO for b in actions(True)[:pickable(actions(True))]]
KINDS = sorted(set(BUTTONS_PICKED))  # the 25 direction x A/B/SELECT combinations; turbo copies merged
KIND = np.array([KINDS.index(b) for b in BUTTONS_PICKED])
FEATURES = {
    "jump": lambda b: bool(b & 1 << BUTTONS["A"]),
    "fire": lambda b: bool(b & 1 << BUTTONS["B"]),
    "left": lambda b: bool(b & 1 << BUTTONS["LEFT"]),
    "right": lambda b: bool(b & 1 << BUTTONS["RIGHT"]),
    "up": lambda b: bool(b & 1 << BUTTONS["UP"]),
    "down": lambda b: bool(b & 1 << BUTTONS["DOWN"]),
    "wait": lambda b: not b & ~(1 << BUTTONS["SELECT"]),
}
HAS = {name: np.array([f(b) for b in BUTTONS_PICKED]) for name, f in FEATURES.items()}


def mutual_information(situations, kinds):
    joint = np.zeros((SITUATIONS, len(KINDS)))
    np.add.at(joint, (situations, kinds), 1)
    joint /= joint.sum()
    outer = joint.sum(1, keepdims=True) * joint.sum(0, keepdims=True)
    nz = joint > 0
    return float((joint[nz] * np.log2(joint[nz] / outer[nz])).sum())


def mi_of(rows, chosen):
    """MI(button kind; situation) over the rows of the chosen tries."""
    keep = chosen[rows[:, 0]]
    return mutual_information(rows[keep, 1], KIND[rows[keep, 2]])


def signal(rows, good, label, rng):
    bad_tries = np.flatnonzero(~good)
    null = []
    for _ in range(NULL_DRAWS):
        chosen = np.zeros(len(good), bool)
        chosen[rng.choice(len(good), good.sum(), replace=False)] = True
        null.append(mi_of(rows, chosen))
    bad = []
    for _ in range(20):  # as many bad tries as good ones where possible (MI's small-sample bias depends on the count)
        chosen = np.zeros(len(good), bool)
        chosen[rng.choice(bad_tries, min(good.sum(), len(bad_tries)), replace=False)] = True
        bad.append(mi_of(rows, chosen))
    g = mi_of(rows, good)
    entropy = -sum(p * np.log2(p) for p in np.bincount(KIND[rows[good[rows[:, 0]], 2]]) / good[rows[:, 0]].sum() if p > 0)
    print(f"  {label}: MI(button; situation) good {g:.3f} bits, bad (same count) {np.mean(bad):.3f}, random tries "
          f"{np.mean(null):.3f} (95th pct {np.percentile(null, 95):.3f}; good beats {np.mean(np.array(null) < g):.0%} of "
          f"draws); button entropy in good tries {entropy:.2f} bits")


def odds(rows, chosen, situations):
    """Per situation and button feature: (share of steps holding it, steps, distinct tries) in the chosen tries."""
    keep = chosen[rows[:, 0]]
    r = rows[keep]
    out = {}
    for s in situations:
        here = r[r[:, 1] == s] if s is not None else r
        out[s] = {name: (HAS[name][here[:, 2]].mean() if len(here) else np.nan) for name in FEATURES}, len(here), len(set(here[:, 0]))
    return out


def rules(rows, good):
    """Where good tries' button odds in a situation differ 1.5x+ from their odds overall (what a reflex table adds to
    plain lineage odds), next to all tries' odds in that situation (what random play holds there anyway)."""
    everyone = np.ones(len(good), bool)
    situations = [None] + list(range(SITUATIONS))
    g, a = odds(rows, good, situations), odds(rows, everyone, situations)
    print("  good tries' odds overall vs all tries': " + ", ".join(f"{n} {g[None][0][n]:.0%} vs {a[None][0][n]:.0%}" for n in FEATURES))
    print("  per situation (10+ good tries there): share of good / all steps; features held 1.5x+ more or less often "
          "than good tries hold them overall (in brackets: all tries in this situation)")
    for s in range(SITUATIONS):
        (gs, gsteps, gtries), (as_, asteps, _) = g[s], a[s]
        if gtries < 10:
            continue
        line = [f"{name} {gs[name]:.0%} [{as_[name]:.0%}]" for name in FEATURES
                if gs[name] * gsteps >= 30 or g[None][0][name] * gsteps >= 30
                if not 1 / 1.5 < (gs[name] + 0.01) / (g[None][0][name] + 0.01) < 1.5]
        print(f"    {situation_name(s):24} {gsteps / g[None][1]:5.1%} / {asteps / a[None][1]:5.1%} ({gtries:4} good tries): " + (", ".join(line) or "-"))


def tables(rows, good):
    r = rows[good[rows[:, 0]]]
    counts = np.zeros((SITUATIONS, len(BUTTONS_PICKED)))
    np.add.at(counts, (r[:, 1], r[:, 2]), 1)
    flat = (counts.sum(0) + 1) / (counts.sum() + len(BUTTONS_PICKED))
    reflex = (counts + PRIOR_STEPS * flat) / (counts.sum(1, keepdims=True) + PRIOR_STEPS)
    return np.tile(flat, (SITUATIONS, 1)), reflex


if __name__ == "__main__":
    data = np.load(sys.argv[1])
    rows, good = data["rows"], data["good"]  # rows: try, situation, action, dx, dy, airborne, picked
    rng = np.random.default_rng(0)
    print(f"{sys.argv[1]}: {len(good)} tries, {good.sum()} good")
    signal(rows, good, "every step", rng)
    signal(rows[rows[:, 6] == 1], good, "pick moments only", rng)
    rules(rows, good)
    flat, reflex = tables(rows, good)
    np.save(f"{sys.argv[2]}-flat.npy", flat)
    np.save(f"{sys.argv[2]}-reflex.npy", reflex)
