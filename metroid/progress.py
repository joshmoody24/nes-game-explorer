"""
A run's progress through NES Metroid, read off the requirement graph in progress.json (version 2: hard gates
only). GRADING ONLY: nothing here is ever shown to the explorer.

    tools/dev python -m metroid.progress <facts.sqlite> [run] [--furthest runs/<name>]

Prints a one-line score, the nodes done (and when), the frontier (not done, requirement met by what the run has held,
and for how long) and the blocked nodes with what they miss. "The run holds X" is a union over its saves.

It also checks the graph against the run and shouts when the run did something the graph calls impossible: a node
done before its requirement was met, or a live save holding a pickup without the items its requirement names.

Twins are told apart by the game's own list of unique pickups (type, map y, map x at $6887), read from the live
saves' states and from the acquisitions rows on those bytes. Only when that names nothing does the cell the acquiring
save stood in (labels) decide, and the line says so.

Rooms are the labels each run stored. Until Dec 22 they named the room the camera scrolled towards, often the next one, so a
room could count as reached a room early; the report compares them with where the live saves stand and says which kind they are.

A boss is dead when a save's memory says so (metroid.memory.kraid_dead / ridley_dead): a live save's state, an
acquisitions row on his statue byte, or with --furthest the furthest saves a chain's chunks wrote (c*/furthest.state),
which can outlive the lineage that killed him. Else his +75 missile capacity jump.
"""
import argparse
import json
import math
import re
import zlib
from collections import defaultdict
from pathlib import Path

import facts
from metroid.memory import ENERGY_TANKS, ITEMS, MAX_MISSILES, at, kraid_dead, ridley_dead, true_cell

GRAPH = Path(__file__).with_name("progress.json")
AREAS = ["Brinstar", "Norfair", "Kraid's Lair", "Tourian", "Ridley's Lair"]
TANKS, GEAR, CAPACITY, HISTORY_COUNT, HISTORY = at(ENERGY_TANKS), at(ITEMS), at(MAX_MISSILES), at(0x6886), at(0x6887)
HISTORY_END = at(0x68FC)
DEAD = {"kraid": kraid_dead, "ridley": ridley_dead}
ICE, WAVE = 128, 64
BITS = (1, 2, 4, 8, 16, 32, 64, 128)
PLAYING_MODES = (3, 9)  # 9: the wait while an item's jingle plays
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


def pickup(low, high):
    """(type, map y, map x) of one entry of the unique item history: IIIIIIXX XXXYYYYY, low byte first."""
    return high >> 2, low & 31, (high & 3) << 3 | low >> 5


def parse(text):
    """'a AND (b OR missiles>=5)' as nested ("all" | "any", [parts]) over atom strings; '' is ("all", [])."""
    tokens = re.findall(r"\(|\)|[A-Za-z_0-9>=]+", text)

    def group(at):
        parts, joiner = [], "all"
        while at < len(tokens) and tokens[at] != ")":
            if tokens[at] in ("AND", "OR"):
                joiner = "all" if tokens[at] == "AND" else "any"
                at += 1
            elif tokens[at] == "(":
                inner, at = group(at + 1)
                parts.append(inner)
                at += 1
            else:
                parts.append(tokens[at])
                at += 1
        return (joiner, parts), at

    return group(0)[0]


def fold(needs, atom, all_of, any_of):
    if isinstance(needs, str):
        return atom(needs)
    parts = [fold(part, atom, all_of, any_of) for part in needs[1]]
    return (all_of if needs[0] == "all" else any_of)(parts)


class Evidence:
    """What the run's facts show, each with the earliest frame count it is known by."""

    def __init__(self, watched):
        self.watched = watched  # the addresses memory_nonzero nodes ask about
        self.gear, self.pickups, self.cells, self.memory, self.areas, self.bosses = {}, {}, {}, {}, {}, {}
        self.capacity, self.tanks = [], []  # (frames, value) each time the run's most rose
        self.pickups_by_cell = {}  # (type, area, y, x) of the acquiring save: used only when the history names nothing
        self.boss_rewards = {}
        self.kits = defaultdict(lambda: [0, math.inf])  # (gear, capacity, pickups): [live saves, earliest found]
        self.best, self.end, self.notes = None, 0, []
        self.placed = self.misplaced = 0  # live saves in play compared with their stored room; those standing in another

    def first(self, known, key, frames):
        known[key] = min(frames, known.get(key, frames))

    def rooms_read(self):
        """Which kind of room the run's labels hold (see the module's docstring)."""
        return "unknown" if not self.placed else "camera" if self.misplaced else "true"

    def look(self, memory, frames):
        """What one save's memory (indexable like Emulator.memory()) shows about bosses and watched bytes."""
        for boss, dead in DEAD.items():
            if dead(memory):
                self.first(self.bosses, boss, frames)
        for address in self.watched:
            if memory[at(address)]:
                self.first(self.memory, address, frames)


def read_cells(connection, run, evidence):
    marks = ",".join("?" * len(PLAYING_MODES))
    for area, y, x, frames in connection.execute(
            f"SELECT l.area, l.map_y, l.map_x, MIN(s.found_at_frames) FROM labels l JOIN saves s ON s.run = l.run AND s.row = l.row "
            f"WHERE l.run = ? AND l.game_mode IN ({marks}) GROUP BY 1, 2, 3", (run, *PLAYING_MODES)):
        evidence.cells[(area, y, x)] = frames
        evidence.first(evidence.areas, area, frames)
    (evidence.end,) = connection.execute("SELECT MAX(found_at_frames) FROM saves WHERE run = ?", (run,)).fetchone()


def read_acquisitions(connection, run, evidence):
    by_save = defaultdict(dict)
    for row, byte, value, frames, area, y, x in connection.execute(
            "SELECT a.row, a.byte, a.value, a.at_frames, l.area, l.map_y, l.map_x FROM acquisitions a "
            "LEFT JOIN labels l ON l.run = a.run AND l.row = a.row WHERE a.run = ? AND a.byte >= ? ORDER BY a.at_frames", (run, TANKS)):
        by_save[(frames, row, area, y, x)][byte] = value
    most_capacity = 0
    for (frames, row, area, y, x), raised in sorted(by_save.items(), key=lambda item: item[0][0]):
        for bit in BITS:
            if raised.get(GEAR, 0) & bit:
                evidence.first(evidence.gear, bit, frames)
        if TANKS in raised:
            evidence.tanks.append((frames, raised[TANKS]))
            evidence.first(evidence.pickups_by_cell, (8, area, y, x), frames)
        if CAPACITY in raised:
            jump, most_capacity = raised[CAPACITY] - most_capacity, raised[CAPACITY]
            evidence.capacity.append((frames, raised[CAPACITY]))
            evidence.first(evidence.boss_rewards if jump >= 75 else evidence.pickups_by_cell, area if jump >= 75 else (9, area, y, x), frames)
        evidence.look(defaultdict(int, raised), frames)
        for low in range(HISTORY, HISTORY_END, 2):
            if low in raised and low + 1 in raised:
                evidence.first(evidence.pickups, pickup(raised[low], raised[low + 1]), frames)


def state_reader(connection):
    """state -> the bytes of its memory (system RAM then cartridge RAM), or None when states can't be unpacked here."""
    try:
        import zstandard
    except ImportError:
        return None
    unpackers = {}

    def unpack(packed):
        if packed[:4] != ZSTD_MAGIC:
            return zlib.decompress(packed)
        number = zstandard.get_frame_parameters(packed).dict_id
        if number not in unpackers:
            data = connection.execute("SELECT data FROM dictionaries WHERE id = ?", (number,)).fetchone()
            unpackers[number] = zstandard.ZstdDecompressor(dict_data=zstandard.ZstdCompressionDict(data[0])) if data else zstandard.ZstdDecompressor()
        return unpackers[number].decompress(packed)

    return lambda packed: memory_of(unpack(packed))


def memory_of(state):
    """An unpacked state's system RAM then cartridge RAM."""
    blocks, offset = {}, 8
    while offset + 8 <= len(state):
        size = int.from_bytes(state[offset + 4:offset + 8], "little")
        blocks[state[offset:offset + 4]] = (offset + 8, size)
        offset += 8 + size
    system, cartridge = blocks[b"LRAM"], blocks[b"SRAM"]
    return state[system[0]:system[0] + system[1]] + state[cartridge[0]:cartridge[0] + cartridge[1]]


def read_states(connection, run, evidence):
    """The live saves' own memory: exact holdings per save. A frame count from here is when the earliest surviving
    holder was found, so an upper bound."""
    memory = state_reader(connection)
    if memory is None:
        evidence.notes.append("zstandard is missing: states not read; pickups come from acquisitions and cells, and saves are not checked one by one")
        return
    read = 0
    for frames, packed, mode, *stored in connection.execute(
            "SELECT s.found_at_frames, t.state, l.game_mode, l.map_y, l.map_x FROM states t JOIN saves s ON s.run = t.run AND s.row = t.row "
            "LEFT JOIN labels l ON l.run = t.run AND l.row = t.row WHERE t.run = ?", (run,)):
        held = memory(packed)
        read += 1
        if mode in PLAYING_MODES:
            evidence.placed += 1
            evidence.misplaced += tuple(stored) != true_cell(held)
        gear, count = held[GEAR], min(held[HISTORY_COUNT], HISTORY_END - HISTORY + 1)
        history = frozenset(pickup(held[low], held[low + 1]) for low in range(HISTORY, HISTORY + count, 2))
        for bit in BITS:
            if gear & bit:
                evidence.first(evidence.gear, bit, frames)
        for entry in history:
            evidence.first(evidence.pickups, entry, frames)
        evidence.look(held, frames)
        kit = evidence.kits[(gear, held[CAPACITY], history)]
        kit[0], kit[1] = kit[0] + 1, min(kit[1], frames)
        strength = (bin(gear).count("1") + held[TANKS] + held[CAPACITY] // 5, frames)
        if evidence.best is None or strength > evidence.best[0]:
            evidence.best = (strength, {"gear": gear, "tanks": held[TANKS], "capacity": held[CAPACITY], "frames": frames})
    evidence.notes.append(f"{read:,} live saves' states read ({len(evidence.kits)} different kits)" if read else
                          "no states for this run: pickups come from acquisitions and cells, and saves are not checked one by one")
    evidence.notes.append({"true": "rooms: where Samus stood",
                           "camera": f"rooms: AS STORED BEFORE DEC 22, the one the camera scrolled towards ({evidence.misplaced:,} of {evidence.placed:,} live saves "
                                       "stand in another): one can count as reached a room early",
                           "unknown": "rooms: which kind they are can't be told without live saves"}[evidence.rooms_read()])


def read_furthest(connection, run, chain, evidence):
    """The furthest save each chunk of a chain wrote (grading.save_furthest): raw states, their row in furthest.json."""
    read = 0
    for chunk in sorted(Path(chain).glob("c*")):
        if not (chunk / "furthest.state").exists():
            continue
        row = json.loads((chunk / "furthest.json").read_text())["save"]
        found = connection.execute("SELECT found_at_frames FROM saves WHERE run = ? AND row = ?", (run, row)).fetchone()
        if found is None:
            evidence.notes.append(f"{chunk}/furthest.json names save {row}, which run {run} doesn't have: skipped")
            continue
        evidence.look(memory_of((chunk / "furthest.state").read_bytes()), found[0])
        read += 1
    evidence.notes.append(f"{read} furthest saves read from {chain}")


def done_frames(node, graph, evidence):
    """(frames, how it is known) when the run has done node, else None."""
    when = node["done_when"]
    if "gear_bit" in when:
        frames = evidence.gear.get(when["gear_bit"])
        if frames is None:
            return None
        if sum(n["done_when"].get("gear_bit") == when["gear_bit"] for n in graph["nodes"]) == 1:
            return frames, "gear bit"
        area, y, x = when["cell"]
        stood = [f for (a, cy, cx), f in evidence.cells.items() if a == area and cy == y and abs(cx - x) <= 1]
        return (max(frames, min(stood)), "gear bit + its room reached") if stood else None
    if "pickup_type" in when:
        frames = [f for (kind, _, _), f in evidence.pickups.items() if kind == when["pickup_type"]]
        return (min(frames), "item history") if frames else None
    if "pickup" in when:
        kind, y, x = when["pickup"]
        if (kind, y, x) in evidence.pickups:
            return evidence.pickups[(kind, y, x)], "item history"
        twins = [n["cell"] for n in graph["nodes"] if n["done_when"].get("pickup", [None])[0] == kind and n["area"] == node["area"]]
        near = lambda a, b: abs(a[0] - b[0]) + abs(a[1] - b[1]) <= 1
        for (k, area, cy, cx), frames in evidence.pickups_by_cell.items():
            if k == kind and area == node["area"] and near((cy, cx), (y, x)) and sum(near(t, (cy, cx)) for t in twins) == 1:
                return frames, "acquiring save's cell"
        return None
    if "reached" in when:
        spot = when["reached"]
        if "y" not in spot:
            return (evidence.areas[spot["area"]], "labels") if spot["area"] in evidence.areas else None
        stood = [f for (a, y, x), f in evidence.cells.items()
                 if a == spot["area"] and spot["y"][0] <= y <= spot["y"][1] and spot["x"][0] <= x <= spot["x"][1]]
        return (min(stood), "labels") if stood else None
    if when.get("boss_dead") in evidence.bosses:
        return evidence.bosses[when["boss_dead"]], "a save's memory"
    if when.get("memory_nonzero") in evidence.memory:
        return evidence.memory[when["memory_nonzero"]], "memory"
    if "or_missile_capacity_jump" in when and node["area"] in evidence.boss_rewards:
        return evidence.boss_rewards[node["area"]], "+75 missile capacity in its area"
    return None


def met_at(needs, done, evidence):
    """The frame count by which the run first held everything needs asks for (inf: not yet)."""
    def atom(name):
        if name.startswith("missiles>="):
            return min((frames for frames, value in evidence.capacity if value >= int(name[10:])), default=math.inf)
        if name == "ice_now":
            return evidence.gear.get(ICE, math.inf)
        return done[name][0] if name in done else math.inf
    return fold(needs, atom, lambda parts: max(parts, default=0), min)


def missing(needs, done, evidence):
    """The atoms still to get, as text: the unmet parts of an AND, or the whole OR when none of it is met."""
    if isinstance(needs, str):
        return [] if met_at(needs, done, evidence) < math.inf else [needs]
    parts = [missing(part, done, evidence) for part in needs[1]]
    if needs[0] == "all":
        return [name for part in parts for name in part]
    return [] if any(not part for part in parts) else ["(" + " OR ".join(name for part in parts for name in part) + ")"]


def impossible_kits(graph, requirement, evidence):
    """[(node, requirement text, live saves, earliest)]: live saves holding a pickup without the items its requirement
    names. Places and bosses in a requirement can't be read off one save, so they count as met; so does ice_now for a
    save holding Wave (it may have swapped)."""
    by_id = {n["id"]: n for n in graph["nodes"]}

    def holds(node, gear, history):
        when = node["done_when"]
        return bool(gear & when["gear_bit"]) if "gear_bit" in when else tuple(when.get("pickup", ())) in history

    found = defaultdict(lambda: [0, math.inf])
    for (gear, capacity, history), (saves, earliest) in evidence.kits.items():
        def atom(name):
            if name.startswith("missiles>="):
                return capacity >= int(name[10:])
            if name == "ice_now":
                return bool(gear & (ICE | WAVE))
            return holds(by_id[name], gear, history) if by_id[name]["kind"] in ("item", "energy_tank", "missile_pack") else True
        for node in graph["nodes"]:
            if node["kind"] in ("item", "energy_tank", "missile_pack") and holds(node, gear, history):
                twins = [n for n in graph["nodes"] if "gear_bit" in node["done_when"] and n["done_when"].get("gear_bit") == node["done_when"]["gear_bit"]] or [node]
                if not any(fold(requirement[n["id"]], atom, all, any) for n in twins):
                    entry = found[node["id"]]
                    entry[0], entry[1] = entry[0] + saves, min(entry[1], earliest)
    return [(by_id[name], saves, earliest) for name, (saves, earliest) in found.items()]


def gear_text(gear, graph):
    names = {n["done_when"]["gear_bit"]: n["name"].split(" (")[0] for n in graph["nodes"] if "gear_bit" in n["done_when"]}
    return ", ".join(names[bit] for bit in sorted(names) if gear & bit) or "nothing"


def report(graph, evidence, name):
    nodes = graph["nodes"]
    requirement = {n["id"]: parse(n["requires"]) for n in nodes}
    done = {n["id"]: found for n in nodes if (found := done_frames(n, graph, evidence))}
    if evidence.best:
        evidence.capacity.append((evidence.best[1]["frames"], evidence.best[1]["capacity"]))
    where = lambda n: f"{AREAS[n['area']]}{'' if n['cell'] is None else ' ' + str(tuple(n['cell']))}"
    million = lambda frames: f"{frames / 1e6:,.0f}M"
    count = lambda kind: sum(n["kind"] == kind and n["id"] in done for n in nodes)
    frontier = [n for n in nodes if n["id"] not in done and not missing(requirement[n["id"]], done, evidence)]
    blocked = [n for n in nodes if n["id"] not in done and n not in frontier]

    print(f"Metroid progress of run {name} at {million(evidence.end)} frames  (grading only)")
    print(f"SCORE: {len(done)} of {len(nodes)} done; frontier {len(frontier)}; items {count('item')}/{graph['counts']['items']}, "
          f"tanks {count('energy_tank')}/{graph['counts']['energy_tanks']}, packs {count('missile_pack')}/{graph['counts']['missile_packs']}")
    for note in evidence.notes:
        print(f"  note: {note}")

    early = [(n, done[n["id"]][0], met) for n in nodes if n["id"] in done and (met := met_at(requirement[n["id"]], done, evidence)) > done[n["id"]][0]]
    kits = impossible_kits(graph, requirement, evidence)
    if early or kits:
        print("\n!!!!!!!! IMPOSSIBLE BY THE GRAPH: THE GRAPH IS WRONG HERE (or a frame count is only an upper bound) !!!!!!!!")
        for n, frames, met in early:
            print(f"  !! {n['id']} done at {million(frames)} but '{n['requires']}' was {'never met' if met == math.inf else 'met only at ' + million(met)}")
        for n, saves, earliest in kits:
            print(f"  !! {saves:,} live saves hold {n['id']} without '{n['requires']}' (earliest found at {million(earliest)})")
    else:
        print("\nGraph check: nothing impossible. Every done node came after its requirement"
              + (", and no live save holds a pickup without the items its requirement names." if evidence.kits else "."))

    print(f"\nDONE ({len(done)}), by the frame count first known:")
    for n in sorted((n for n in nodes if n["id"] in done), key=lambda n: done[n["id"]][0]):
        frames, how = done[n["id"]]
        print(f"  {million(frames):>7}  {n['id']:26} {n['name']} [{where(n)}; {how}]")
    print(f"  the run's most: missile capacity {max((v for _, v in evidence.capacity), default=0)}, energy tanks {max((v for _, v in evidence.tanks), default=0)}")
    if evidence.best:
        best = evidence.best[1]
        print(f"  best single live save: {gear_text(best['gear'], graph)}; {best['tanks']} tanks; missile capacity {best['capacity']} (found at {million(best['frames'])})")
    for (kind, y, x), frames in sorted(evidence.pickups.items()):
        if kind in (8, 9) and not any(n["done_when"].get("pickup") == [kind, y, x] for n in nodes):
            print(f"  WARNING: the item history names a pickup of type {kind} at ({y},{x}) that the graph has no node for")
    doors = sorted((frames, y, x) for (kind, y, x), frames in evidence.pickups.items() if kind == 10)
    if doors:
        print("  missile doors opened (item history): " + ", ".join(f"({y},{x}) by {million(f)}" for f, y, x in doors))
    if evidence.gear.get(WAVE) and evidence.gear.get(ICE):
        print("  CAREFUL: the run has held both Ice and Wave; they replace each other, so ice_now may be wrong for the save that matters")

    print(f"\nFRONTIER ({len(frontier)}): not done, requirement held by the run; longest available first")
    for n in sorted(frontier, key=lambda n: met_at(requirement[n["id"]], done, evidence)):
        since = met_at(requirement[n["id"]], done, evidence)
        print(f"  {n['id']:26} available {million(evidence.end - since):>7} (since {million(since)})  needs: {n['requires'] or 'nothing'}  [{where(n)}; {n['confidence']}]")
    open_ids = {n["id"] for n in frontier}
    print(f"\nBLOCKED ({len(blocked)}): what is missing (* = on the frontier)")
    for n in blocked:
        lacks = dict.fromkeys(missing(requirement[n["id"]], done, evidence))
        print(f"  {n['id']:26} needs {n['requires']}; missing: " + ", ".join(m + ("*" if m in open_ids else "") for m in lacks) + f"  [{where(n)}; {n['confidence']}]")


def evidence_of(connection, run, graph, furthest=None):
    """Everything the run's facts (and with furthest, a chain's folder) show, for done_frames."""
    evidence = Evidence({n["done_when"]["memory_nonzero"] for n in graph["nodes"] if "memory_nonzero" in n["done_when"]})
    facts.unpacked(connection, run, "saves", ("row", "found_at_frames"))
    facts.unpacked(connection, run, "labels")
    read_cells(connection, run, evidence)
    read_acquisitions(connection, run, evidence)
    read_states(connection, run, evidence)
    if furthest:
        read_furthest(connection, run, furthest, evidence)
    return evidence


def main():
    parser = argparse.ArgumentParser(description="A run's progress through NES Metroid (grading only)")
    parser.add_argument("database")
    parser.add_argument("run", type=int, nargs="?")
    parser.add_argument("--furthest", help="a chain's runs folder (runs/<name>): also read its chunks' furthest saves")
    args = parser.parse_args()
    database, run = args.database, args.run
    graph = json.loads(GRAPH.read_text())
    connection = facts.reader(database)
    run = run if run is not None else connection.execute("SELECT MIN(id) FROM runs").fetchone()[0]
    (name,) = connection.execute("SELECT name FROM runs WHERE id = ?", (run,)).fetchone()
    report(graph, evidence_of(connection, run, graph, args.furthest), f"{run} ({name})")


if __name__ == "__main__":
    main()
