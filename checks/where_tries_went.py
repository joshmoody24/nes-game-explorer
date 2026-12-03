"""
Where one run's (or chunk's) tries went and what paid, from its per-try log (segments.npz) and places only, no
checkpoint load: hit rate, tries and yield by kind of start save, how concentrated attention was over rooms, and
how concentrated the payoff was.

Usage: python -m checks.where_tries_went <run> <first new row>
  first new row: the number of saves the run resumed with (its "resumed N saves" line); 0 for a fresh run.
"""
import sys
from collections import Counter

import numpy as np

import checkpoints
from go_explore import dominated
from places import is_record, room_of


def main():
    run, first_new = sys.argv[1], int(sys.argv[2])
    log = np.load(f"runs/{run}/segments.npz")
    start, new, frames = log["start"], log["new_places"], log["frames"]
    places = checkpoints.load(f"runs/{run}/places.pkl.z")
    made = [p for p in places[first_new:first_new + int(new.sum())] if p is not None]
    kind = np.array(["record" if places[i] is not None and is_record(places[i]) else "map" for i in start])
    print(f"{run}: {len(start)} tries, {frames.sum() / 1e6:.0f}M frames, {new.sum()} new saves; tries that found anything: {(new > 0).mean():.0%}")
    for k in ("map", "record"):
        m = kind == k
        print(f"  from {k} saves: {m.mean():.0%} of tries, found anything {(new[m] > 0).mean():.0%}, new saves per try {new[m].mean():.2f}")
    made_map = [p for p in made if not is_record(p)]
    print(f"  new saves: {len(made) - len(made_map)} records, {len(made_map)} map saves")
    rooms = Counter(room_of(places[i]) for i in start if places[i] is not None)
    print(f"  tries spread over {len(rooms)} rooms; the busiest 10 took {sum(c for _, c in rooms.most_common(10)) / len(start):.0%}")
    if made_map:
        maps = made_map + [p for p in places[:first_new] if p is not None and not is_record(p)]
        print(f"  new map saves already outheld at birth: {dominated(maps, [True] * len(maps))[:len(made_map)].mean():.0%}")
        made_rooms = Counter(room_of(p) for p in made_map)
        by_yield = sorted(rooms, key=lambda r: made_rooms.get(r, 0) / rooms[r], reverse=True)
        for share in (0.5, 0.8, 0.95):
            found = tries = 0
            for count, r in enumerate(by_yield, 1):
                found, tries = found + made_rooms.get(r, 0), tries + rooms[r]
                if found >= share * len(made_map):
                    print(f"  {share:.0%} of new map saves came from {count} rooms, which got {tries / len(start):.0%} of tries")
                    break


if __name__ == "__main__":
    main()
