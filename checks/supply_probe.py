"""
Is a hoarded byte a real supply? From saves just before the byte went down in a run (where it was spent), runs paired
tries: the same buttons from the save as stored and from the save with the byte set to 0. A real supply changes what
the tries reach; a byte the game ignores changes nothing. Reads a facts file; offers nothing to any archive.

Usage: python -m checks.supply_probe <facts.sqlite> [sites per byte] [pairs per site] [workers]
"""

import dataclasses
import json
import os
import sqlite3
import sys
import time
from collections import defaultdict
from multiprocessing import get_context

import numpy as np
from scipy.stats import binomtest

import hoard
import states
from emulator import Emulator
from explorers import ROM, Settings, explore, place_of_state
from shared_places import Known


def spend_sites(connection, run, hoard_list):
    """{byte: [parent rows with a stored state whose child holds less of byte]}."""
    lists = dict(connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
    sites = defaultdict(set)
    for parent, child_blob, child_list, parent_blob, parent_list in connection.execute(
            "SELECT s.parent, s.supplies, s.hoarding, p.supplies, p.hoarding FROM saves s JOIN saves p ON p.run = s.run AND p.row = s.parent "
            "JOIN states t ON t.run = s.run AND t.row = s.parent WHERE s.run = ?", (run,)):
        child = hoard.holdings_by_byte(lists[child_list], child_blob)
        before = hoard.holdings_by_byte(lists[parent_list], parent_blob)
        for byte, amount in child.items():
            if byte in before and amount < before[byte]:
                sites[byte].add(parent)
    return {byte: sorted(rows) for byte, rows in sites.items() if byte in hoard.listed(hoard_list) and byte.isdigit()}


def reached(emulator, settings, state, seed):
    segment = explore(emulator, np.random.default_rng(seed), settings, Known(), 0, state, 0,
                      place_of_state(emulator, state, settings), emulator.scroll(state))
    return set(segment.candidates), segment.frames  # keys: each new place (with its kind) the try kept a visit at


def _site(task):
    facts_file, run, settings, byte, row, pairs = task
    connection = sqlite3.connect(f"file:{facts_file}?mode=ro", uri=True)
    states.use(connection)
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    state = states.unpack(connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, row)).fetchone()[0])
    offset = emulator.state_offsets([int(byte)])[0]
    poked = bytearray(state)
    poked[offset] = 0
    poked = bytes(poked)
    results, frames = [], 0
    for seed in range(pairs):
        kept, f1 = reached(emulator, settings, state, seed)
        without, f2 = reached(emulator, settings, poked, seed)
        frames += f1 + f2
        results.append((len(kept - without), len(without - kept)))
    return byte, row, int(state[offset]), results, frames


def main():
    facts_file = sys.argv[1]
    sites_per_byte, pairs, workers = (int(a) for a in (sys.argv[2:] + ["20", "25", "3"][len(sys.argv) - 2:])[:3])
    connection = sqlite3.connect(f"file:{facts_file}?mode=ro", uri=True)
    run, stored = connection.execute("SELECT id, settings FROM runs ORDER BY id LIMIT 1").fetchone()
    hoard_list = connection.execute("SELECT list FROM hoardings WHERE run = ? ORDER BY id DESC LIMIT 1", (run,)).fetchone()[0]
    fields = {f.name for f in dataclasses.fields(Settings)}
    settings = dataclasses.replace(Settings(**{k: v for k, v in json.loads(stored or "{}").items() if k in fields}), hoard_list=hoard_list)
    sites = spend_sites(connection, run, hoard_list)
    rng = np.random.default_rng(0)
    tasks = [(facts_file, run, settings, byte, int(row), pairs) for byte, rows in sorted(sites.items())
             for row in rng.choice(rows, min(sites_per_byte, len(rows)), replace=False)]
    print(f"run {run}, hoard list {hoard_list}; spend sites per byte {({b: len(r) for b, r in sorted(sites.items())})}; "
          f"{len(tasks)} sites x {pairs} pairs on {workers} workers", flush=True)
    started = time.perf_counter()
    by_byte = defaultdict(list)
    total_frames = 0
    with get_context("spawn").Pool(workers) as pool:
        for byte, row, held, results, frames in pool.imap_unordered(_site, tasks):
            by_byte[byte].append(results)
            total_frames += frames
            lost, gained = map(sum, zip(*results))
            print(f"  byte {byte} save {row} (held {held}): places lost without it {lost}, gained {gained}, "
                  f"pairs that differ {sum(a + b > 0 for a, b in results)}/{len(results)}", flush=True)
    seconds = time.perf_counter() - started
    print(f"\n{total_frames / 1e6:.1f}M frames in {seconds:.0f}s ({total_frames / seconds:.0f} frames/s on {workers} workers)")
    print("byte  sites  pairs  differ  lost  gained  sign-test p  pairs until p<0.01")
    for byte, sites_results in sorted(by_byte.items()):
        flat = [pair for site in sites_results for pair in site]
        order = [pair for k in range(pairs) for site in sites_results for pair in site[k:k + 1]]  # interleaved: as a run would see them
        def p_of(pairs_seen):
            ups = sum(a > b for a, b in pairs_seen)
            downs = sum(a < b for a, b in pairs_seen)
            return binomtest(ups, ups + downs).pvalue if ups + downs else 1.0
        until = next((n for n in range(1, len(order) + 1) if p_of(order[:n]) < 0.01), None)
        lost, gained = map(sum, zip(*flat))
        print(f"{byte:>5} {len(sites_results):>6} {len(flat):>6} {sum(a + b > 0 for a, b in flat):>7} {lost:>5} {gained:>7}  "
              f"{p_of(flat):>11.2g}  {until}")


if __name__ == "__main__":
    main()
