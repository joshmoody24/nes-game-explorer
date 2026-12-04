"""
Places by statistical bisimulation over transitions pooled across routes (Josh, Dec 4: "how a human builds a mental
map"), scored for exploration on step data from checks/places/steps.py. Grading uses the game's own spots only.

A state starts as the sprite-free background look. Each round, a state's steps are grouped by the state before them;
groups whose next looks, action by action, follow the same distribution (total variation below TV where both have
data) stay one state, others split off. Repeated until no state splits. Places = (state, the player's spot on
screen in SPOT px), the spot read straight off the screen as a person would.

Scores, with routes in archive order as time:
  V          V-measure against the game's spot (32 px block) and against its map cell
  recall     of the steps that first reach a never-seen real spot, the share that also make a never-seen place
  false new  of the never-seen places, the share made at an already-seen real spot
  frontier   pick a place at random, then one of its steps: the chance it is in a real cell first reached in the
             last 10% of steps (what a place-by-place search spends on new ground)
Usage: python bisim.py <steps.npz>
"""
import sys
from collections import Counter, defaultdict

import numpy as np

import os
TV = float(os.environ.get("TV", 0.3))
MIN_STEPS = int(os.environ.get("MIN_STEPS", 20))  # per action, both sides, before two groups' next looks are compared
SPOT = 64

d = np.load(sys.argv[1])
route, acts, truth, dead, backs, onscreen = (d[k] for k in ("route", "acts", "truth", "dead", "backs", "onscreen"))
n = len(route)
spot = np.unique(truth, axis=0, return_inverse=True)[1].ravel()
cell = np.unique(truth[:, :3], axis=0, return_inverse=True)[1].ravel()
first_cell_step = {}
for t, c in enumerate(cell.tolist()):
    first_cell_step.setdefault(c, t)
frontier_cells = {c for c, t in first_cell_step.items() if t >= 0.9 * n}
in_frontier = np.array([c in frontier_cells for c in cell.tolist()])


def ids(rows):
    rows = np.asarray(rows)
    return np.unique(rows if rows.ndim == 1 else rows.reshape(len(rows), -1), axis=0, return_inverse=True)[1].ravel()


def v_measure(labels, truth_ids):
    def entropy(counts):
        p = np.asarray([c for c in counts if c], float); p /= p.sum(); return -(p * np.log(p)).sum()
    joint = Counter(zip(labels.tolist(), truth_ids.tolist()))
    hj, hl, ht = entropy(joint.values()), entropy(np.bincount(labels)), entropy(np.bincount(truth_ids))
    homogeneity, completeness = 1 - (hj - hl) / ht, 1 - (hj - ht) / hl
    return 2 * homogeneity * completeness / (homogeneity + completeness)


def score(name, labels):
    labels = ids(labels)
    seen_place, seen_spot = set(), set()
    reach, reach_new, new_places, new_false = 0, 0, 0, 0
    for p, s in zip(labels.tolist(), spot.tolist()):
        new_p, new_s = p not in seen_place, s not in seen_spot
        reach += new_s; reach_new += new_s and new_p
        new_places += new_p; new_false += new_p and not new_s
        seen_place.add(p); seen_spot.add(s)
    share = np.bincount(labels, weights=in_frontier) / np.bincount(labels)
    print(f"{name:44} {labels.max() + 1:7} places  V spot {v_measure(labels, spot):.3f} cell {v_measure(labels, cell):.3f}  "
          f"recall {reach_new / reach:5.1%}  false new {new_false / new_places:5.1%}  frontier {share.mean():5.1%}", flush=True)


print(f"{n} steps, {spot.max() + 1} real spots, {cell.max() + 1} real cells, frontier {in_frontier.mean():.1%} of steps")
score("dead reckoning, 32 px", dead // 2)
score("dead reckoning, 64 px", dead // 4)
look = ids({'coarse': backs, 'medium': d['medium'], 'full': d['full']}[os.environ.get('LOOK', 'coarse')])
score("background look", look)
spot_on_screen = onscreen // SPOT
score("background look + spot on screen", np.c_[look, spot_on_screen])

same_route_next = np.r_[route[1:] == route[:-1], False]
same_route_prev = np.r_[False, route[1:] == route[:-1]]
next_look = np.r_[look[1:], -1]
actions = np.unique(acts)
state = look.copy()
for rnd in range(1, 13):
    prev_state = np.where(same_route_prev, np.r_[-1, state[:-1]], -1)
    new_state = np.empty(n, np.int64)
    counter = 0
    order = np.argsort(state, kind="stable")
    bounds = np.flatnonzero(np.r_[True, state[order][1:] != state[order][:-1], True])
    for a, b in zip(bounds[:-1], bounds[1:]):
        members = order[a:b]
        groups = defaultdict(list)
        for m in members.tolist():
            groups[prev_state[m]].append(m)
        clusters = []  # (members, {action: Counter of next looks})
        for g in sorted(groups.values(), key=len, reverse=True):
            dist = defaultdict(Counter)
            for m in g:
                if same_route_next[m]:
                    dist[acts[m]][next_look[m]] += 1
            home = None
            for c in clusters:
                differs = False
                for act, counts in dist.items():
                    other = c[1].get(act)
                    if other is None or sum(counts.values()) < MIN_STEPS or sum(other.values()) < MIN_STEPS:
                        continue
                    total_a, total_b = sum(counts.values()), sum(other.values())
                    tv = 0.5 * sum(abs(counts[k] / total_a - other[k] / total_b) for k in set(counts) | set(other))
                    if tv > TV:
                        differs = True
                        break
                if not differs:
                    home = c
                    break
            if home is None:
                clusters.append((list(g), dist))
            else:
                home[0].extend(g)
                for act, counts in dist.items():
                    home[1][act].update(counts)
        for members_of, _ in clusters:
            new_state[members_of] = counter
            counter += 1
    split = counter > state.max() + 1
    state = new_state
    if rnd in (1, 2, 4, 8, 12) or not split:
        score(f"bisimulation, round {rnd}", state)
        score(f"bisimulation, round {rnd} + spot on screen", np.c_[state, spot_on_screen])
    if not split:
        print(f"stable after {rnd} rounds")
        break

# Over stretches (consecutive steps with one look) instead of steps: a room's interior predicts the same next step in
# two rooms built alike; where you go next (the next different look) is what tells them apart.
new_stretch = np.r_[True, (route[1:] != route[:-1]) | (look[1:] != look[:-1])]
sid = np.cumsum(new_stretch) - 1
s_look, s_route = look[new_stretch], route[new_stretch]
m = len(s_look)
s_same_next = np.r_[s_route[1:] == s_route[:-1], False]
s_same_prev = np.r_[False, s_route[1:] == s_route[:-1]]
s_next = np.r_[s_look[1:], -1]
state = s_look.copy()
for rnd in range(1, 21):
    prev_state = np.where(s_same_prev, np.r_[-1, state[:-1]], -1)
    new_state = np.empty(m, np.int64)
    counter = 0
    order = np.argsort(state, kind="stable")
    bounds = np.flatnonzero(np.r_[True, state[order][1:] != state[order][:-1], True])
    for a, b in zip(bounds[:-1], bounds[1:]):
        groups = defaultdict(list)
        for k in order[a:b].tolist():
            groups[prev_state[k]].append(k)
        clusters = []
        for g in sorted(groups.values(), key=len, reverse=True):
            dist = Counter(s_next[k] for k in g if s_same_next[k])
            home = None
            for c in clusters:
                ta, tb = sum(dist.values()), sum(c[1].values())
                if ta < MIN_STEPS or tb < MIN_STEPS:
                    home = c if ta < MIN_STEPS else None  # too little to tell: joins the biggest alike group
                    if home is not None:
                        break
                    continue
                if 0.5 * sum(abs(dist[x] / ta - c[1][x] / tb) for x in set(dist) | set(c[1])) <= TV:
                    home = c
                    break
            if home is None:
                clusters.append((list(g), dist))
            else:
                home[0].extend(g)
                home[1].update(dist)
        for members_of, _ in clusters:
            new_state[members_of] = counter
            counter += 1
    split = counter > state.max() + 1
    state = new_state
    if rnd in (1, 2, 4, 8, 12, 20) or not split:
        score(f"stretch bisimulation, round {rnd}", state[sid])
        score(f"stretch bisimulation, round {rnd} + spot", np.c_[state[sid], spot_on_screen])
        stretch_start = np.flatnonzero(new_stretch)[sid]
        score(f"stretch bisimulation, round {rnd} + moved in stretch, 32 px", np.c_[state[sid], (dead - dead[stretch_start]) // 2])
    if not split:
        print(f"stretches stable after {rnd} rounds")
        break
