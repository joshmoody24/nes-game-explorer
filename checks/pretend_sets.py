"""
How sets of options do in the pretend games (pretend_worlds.py), for trial.py. Usage: python -m checks.pretend_sets '[["--item-age"], []]'
prints {"games": [{world: tries to its goal, seed by seed} of each set], "unplayed": the options no pretend game can play}.
"""
import dataclasses
import functools
import inspect
import json
import multiprocessing
import os
import sys

import go_explore
import pretend
from checks.pretend_check import WORLDS

SEEDS, MOST_TRIES = 40, 1000  # with 20 seeds a loss of 287 tries against 160 went unseen


def settings(options):
    args, its = go_explore.parse_arguments(["pretend", *" ".join(options).split()])
    return dataclasses.asdict(its) | dataclasses.asdict(go_explore.policy_of(args))


def tries(job):
    rule, world, seed = job
    return pretend.play(WORLDS[world], seed, MOST_TRIES, **dict(rule)).tries


def main(sets):
    today, known = settings([]), inspect.signature(pretend.play).parameters
    rules = [tuple((name, value) for name, value in settings(options).items() if name in known) for options in sets]
    jobs = [(rule, world, seed) for rule in dict.fromkeys(rules) for world in WORLDS for seed in range(SEEDS)]
    with multiprocessing.get_context("fork").Pool(len(os.sched_getaffinity(0))) as pool:
        took = dict(zip(jobs, pool.map(tries, jobs, chunksize=4)))
    changed = lambda option: {name for name, value in settings([option]).items() if value != today[name]}
    return {"games": [{world: [took[rule, world, seed] for seed in range(SEEDS)] for world in WORLDS} for rule in rules],
            "unplayed": sorted(option for option in {option for options in sets for option in options} if changed(option) - set(known))}


if __name__ == "__main__":
    print(json.dumps(main(json.loads(sys.argv[1]))))
