"""
"What if the very same thing happened again, and again?" Ordinary tries; whenever a byte moves while she stays in the room, go back to just before, set it to what the step made of it, play the
same step, and so on until a value comes back. Where on that way the game does something else, play on: does something change for good that never changed in the run?
hop.py <cores> <seeds a+b> <M frames a room, at most> <which: tourian,boss,other:<n>:<dice>[:<source>]> <name=start.sqlite> ..   (TODAY=1: weak.ask beside it)
"""
import one_thread, sys, os, json, time, collections, multiprocessing, numpy as np
import game, weak, workers
from listening import probe_input
from places import SCREEN
from reckoning import Reckoning
from supplies import even_odds
from base import KEY, TRY, opened, few_of, crowd

PLAYS = 16  # on from a moment, shared by its outcomes; those whose value is nearest to where the byte stood first


class Moment:
    """Just before a step: what its button does to memory with some bytes set."""
    def __init__(self, state, button):
        self.e, self.state, self.button, self.own = workers.emulator(), state, button, workers.emulator().memory(state).copy()
        self.really = self.after({})
        self.next = self.e.save()

    def start(self, values):
        copy = bytearray(self.state)
        for place, value in zip(self.e.state_offsets(list(values)).tolist() if values else [], values.values()):
            copy[place] = value
        self.e.load(bytes(copy))

    def after(self, values):
        self.start(values)
        weak.press((self.button,))
        return self.e.memory().copy()


def again(moment, bytes_):
    """{byte: {value: what else changes}} on the way each byte goes if the same step happens again and again: from what it made of the byte, until a value comes back."""
    found, been = {b: {} for b in bytes_}, {b: {int(moment.own[b])} for b in bytes_}
    going = {b: int(moment.really[b]) for b in bytes_}

    def step(part):
        memory = moment.after(part)
        changed = memory != moment.really
        changed[list(part)] = False
        if len(part) > 1 and changed.any():
            first = dict(list(part.items())[:len(part) // 2])
            return step(first) | step({b: v for b, v in part.items() if b not in first})
        if changed.any():
            found[next(iter(part))][next(iter(part.values()))] = tuple((int(b), int(memory[b])) for b in np.flatnonzero(changed))
        return {b: int(memory[b]) for b in part}

    while going := {b: v for b, v in going.items() if v not in been[b]}:
        for b, v in going.items():
            been[b].add(v)
        going = {b: v for half in (True, False) if (part := {b: v for b, v in going.items() if bool(found[b]) == half}) for b, v in step(part).items()}
    return found, {b: len(values) for b, values in been.items()}


def for_good(moment, byte, value, still, before, luck_seed, late=False):
    """The bits that never changed and now do for good, with byte at value just before the step; late: set just after it instead, to what the step would have made of it."""
    luck = np.random.default_rng(luck_seed)
    e = moment.e
    moment.start({} if value is None else {byte: value})
    weak.press((moment.button,))
    if late:
        e.load(weak.poked(moment.next, {byte: int(e.memory()[byte])}))
    weak.press(even_odds(luck, weak.LOOK))
    memory = e.memory().copy()
    new = still & (memory ^ before)
    new[byte] = 0
    if new.any():
        for button in map(int, even_odds(luck, weak.LOOK)):
            weak.press((button,))
            new &= ~(e.memory() ^ memory)
    if new.any() and probe_input(e, e.save())[0] <= game.current().frozen_diff:
        new[:] = 0
    return new, memory


def wins(moment, byte, values, still, before, luck):
    """{(value, mark's byte, bits, what they became)}"""
    won = set()
    for seed in map(int, luck.integers(1 << 30, size=max(1, PLAYS // len(values)))):
        really = None
        for value in values:
            new, memory = for_good(moment, byte, value, still, before, seed)
            if new.any():
                really = for_good(moment, byte, None, still, before, seed)[0] if really is None else really
                new &= ~really
                if new.any():
                    new &= ~for_good(moment, byte, value, still, before, seed, late=True)[0]
                won |= {(value, int(b), bit, int(memory[b]) & bit) for b in np.flatnonzero(new) for bit in (1 << k for k in range(8)) if int(new[b]) & bit}
    return won


def ask(job):
    source, name, states, known, seed, most = job
    e, luck, t = workers.emulator(), np.random.default_rng((seed, *map(ord, name))), time.time()
    began, watching = e.frames_run, 0
    copies = [copy for state in states for copy in (state, weak.poked(state, known.most))]
    won, lost, moments, named, log, kinds, spent = collections.defaultdict(collections.Counter), collections.Counter(), collections.Counter(), {}, [], collections.Counter(), {}
    key = KEY.get(name, ())
    tries, keyed = 0, 0
    while e.frames_run - began < most:
        tries += 1
        state = copies[int(luck.integers(len(copies)))]
        e.load(state)
        camera, after, now, seen = Reckoning(e, state, (0, 0), {}), state, e.memory(state).copy(), set()
        for button in [0, *map(int, even_odds(luck, TRY))]:
            before, memory = after, now
            e.load(before)
            weak.press((button,))
            watching += 4
            after = e.save()
            camera.step(after)
            if not (camera.sure and all(abs(moved) < SCREEN / 2 for moved in camera.position)):
                break
            now = e.memory(after).copy()
            todo = {(b, bool(now[b] > memory[b])) for b in np.flatnonzero(now != memory).tolist()} - seen
            keyed += any(b in key for b, _ in todo)
            todo = [k for k in sorted(todo) if k not in named and (k not in spent or 0 < max(won[k].values(), default=0) >= lost[k] or spent[k] * (len(+moments) if moments[k] else len(spent)) <= watching)]
            seen |= set(todo)
            if not todo:
                continue
            weak.press(even_odds(luck, 2 * weak.LOOK))
            if probe_input(e, e.save())[0] <= game.current().frozen_diff:
                continue  # she wouldn't live to see what it changes
            moment = Moment(before, button)
            does, way = again(moment, [b for b, _ in todo])
            for k in todo:
                byte, its = k[0], does[k[0]]
                first = {}
                for value, what in its.items():  # in the order they come
                    first.setdefault(what, value)
                sizes = collections.Counter(its.values())
                sizes[()] = way[byte] - len(its)
                count = first and max(sizes.values()) > len(sizes)
                kinds["count" if count else "heard" if first else "unheard"] += 1
                spent_before = e.frames_run
                got = wins(moment, byte, list(first.values())[:PLAYS], known.still, known.value, luck) if count else set()
                spent[k] = spent.get(k, 0) + e.frames_run - spent_before + 4 * way[byte] if first else float("inf")
                moments[k] += bool(count)
                won[k].update({(value, *mark) for near, *mark in got for value, does_so in its.items() if does_so == its[near]})
                best = max(won[k].values(), default=0)
                lost[k] = moments[k] - best
                if got or byte in key:
                    log.append(dict(k=k, at=int(moment.own[byte]), way=way[byte], ways=len(first), won=sorted(got)[:12] if byte in key else len(got), values=sorted({g[0] for g in got})[:16], best=best, frames=e.frames_run - began))
                if best >= weak.WINS and best > lost[k]:
                    named[k] = dict(byte=byte, rose=k[1], moments=moments[k], marks=[m for m, n in won[k].items() if n == best][:40], way=way[byte], ways=len(first), frames=e.frames_run - began, tries=tries)
    return dict(source=source, room=name, seed=seed, saves=len(states), tries=tries, watching=watching, frames=e.frames_run - began, seconds=round(time.time() - t), key_moments=keyed, asked=len(moments), kinds=dict(kinds),
                named=list(named.values()), log=[one for one in log if one["k"][0] in key or one["best"] > 1][:400])


def today(job):
    """weak.ask on the same saves, for as many frames."""
    source, name, states, known, seed, most = job
    t = time.time()
    found, falling, frames = weak.ask(known, seed, most, (("room", *map(ord, name[:2])), states))
    return dict(source=source, room=name, seed=seed, saves=len(states), today=True, asked=falling, frames=frames, seconds=round(time.time() - t),
                named=[dict(byte=byte, rose=False, marks=[(1, b, bit, now & bit) for (b, bits, now), _ in marks for bit in (1 << k for k in range(8)) if bits & bit], wins=wins, tries=tries) for byte, marks, wins, tries in found])


def either(job):
    return (today if job[0] else ask)(job[1:])


def main():
    cores, seeds, most, which, *files = sys.argv[1:]
    which, seeds, jobs = [w.split(":") for w in which.split(",")], [int(s) for s in seeds.split("+")], []
    for nth, file in enumerate(files):
        source, path = file.split("=")
        known, by = opened(os.path.expanduser(path))
        rooms = {}
        for kind, *more in which:
            if kind == "boss":
                rooms |= {name: by[name] for name in ("kraid", "ridley") if by[name]}
            elif kind == "other" and (len(more) < 3 or more[2] == source):
                ordinary = sorted(room for room in by if len(room) == 3)
                rooms |= {str(ordinary[int(k)]): by[ordinary[int(k)]] for k in np.random.default_rng(int(more[1])).permutation(len(ordinary))[:int(more[0])]}
            elif kind == "tourian" and not nth:
                still = known.still.copy()
                for name in ("zebetites", "mother brain"):  # in the order a run meets them
                    saves = crowd(name, np.random.default_rng(2))
                    for save in saves:
                        still &= ~(workers.emulator().memory(save) ^ known.value)
                    jobs += [("tourian", name, few_of(saves, seed), known._replace(still=still.copy()), seed, float(most) * 1e6) for seed in seeds]
        jobs += [(source, name, few_of(states, seed), known, seed, float(most) * 1e6) for name, states in rooms.items() for seed in seeds]
    print(len(jobs), "askings", flush=True)
    with multiprocessing.get_context("fork").Pool(int(cores)) as pool, open(os.environ["JOB_OUT"] + "/rows.jsonl", "w") as out:
        for row in pool.imap_unordered(either, [(old, *job) for job in jobs for old in ((0, 1) if 'TODAY' in os.environ else (0,))], chunksize=1):
            print(json.dumps(row), file=out, flush=True)
            print(row["source"], row["room"], "seed", row["seed"], "TODAY" if "today" in row else f"{row['tries']} tries, {row['kinds']} key moments {row['key_moments']}", f"{row['frames'] / 1e6:.2f}M {row['seconds']}s; named", [hex(n["byte"]) for n in row["named"]], flush=True)


if __name__ == "__main__":
    main()
