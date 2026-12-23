"""
The pretend worlds (pretend_worlds.py) against the keep rule and the choice of this code: how many tries to the goal,
beside random buttons from the start (blind) and the same buttons from the save truly nearest the goal (knowing).
Usage: python -m checks.pretend_check [--seeds 20] [--most-tries 4000] [WORLD ...]
"""
import argparse
from statistics import median

from scipy.stats import mannwhitneyu

import pretend_worlds
import keep
from pretend import World, play, play_blind, play_knowing, steps_to_goal

WORLDS = {name: world for name, world in vars(pretend_worlds).items() if isinstance(world, World)}
RULES = {"today": {}, "--item-age": {"item_age": True}, "--proven-health": {"proven_health": True}, "errands, today's keep rule": {"errands": True},
         "--errands": {"errands": True, "keep_rule": keep.FOR_ERRANDS}, "--errands --item-age": {"errands": True, "keep_rule": keep.FOR_ERRANDS, "item_age": True}}


def middle(tries, most_tries):
    return f">{most_tries}" if median(tries) > most_tries else f"{median(tries):.0f}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("worlds", nargs="*", default=list(WORLDS))
    parser.add_argument("--seeds", type=int, default=20)
    parser.add_argument("--first-seed", type=int, default=0)
    parser.add_argument("--most-tries", type=int, default=4000)
    args = parser.parse_args()
    seeds, most = range(args.first_seed, args.first_seed + args.seeds), args.most_tries
    print("| world | rule | tries, middle seed | never | wins made / kept | v today (p) |\n|---|---|---|---|---|---|")
    for name in args.worlds:
        world = WORLDS[name]
        left = steps_to_goal(world)
        for player, tries in (("blind", [play_blind(world, seed, most) for seed in seeds]),
                              ("knowing", [play_knowing(world, seed, most, left) for seed in seeds])):
            print(f"| {name} | {player} | {middle(tries, most)} | {sum(t > most for t in tries)} | | |", flush=True)
        today = None
        for rule, options in RULES.items():
            scores = [play(world, seed, most, **options) for seed in seeds]
            tries = [score.tries for score in scores]
            today = today or tries
            print(f"| {name} | {rule} | {middle(tries, most)} | {sum(t > most for t in tries)} | {sum(s.made for s in scores)} / "
                  f"{sum(s.kept for s in scores)} | {mannwhitneyu(tries, today).pvalue:.2g} |", flush=True)


if __name__ == "__main__":
    main()
