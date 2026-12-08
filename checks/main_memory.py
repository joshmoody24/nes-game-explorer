"""
Where the main explorer process's memory goes: the archive's containers and the journal's unwritten rows, each with
everything it reaches. An object several structures reach (a place, a supplies tuple) is charged to the first of them
in the table's order, so the sizes add up to the whole.

Usage: python -m checks.main_memory <go_explore arguments>
       one real chunk; prints the table of bytes per row the chunk added, just before its facts are written (the
       chunk's peak), with the process's own resident memory per row (by quarter of the rows: start-up costs fade),
       what malloc_trim hands back then and once the chunk ended, and the table per save of the archive compacted
       python -X tracemalloc -m checks.main_memory ...   also what Python allocated per row, by line (slower)
"""
import ctypes
import dataclasses
import gc
import sys
import tracemalloc
import types

FIRST = ("supplies", "places", "routes")  # charged before the structures that share their objects (updates, folded, known, the journal)
UNSIZED = (type, types.ModuleType, types.FunctionType, types.BuiltinFunctionType, types.MethodType)


def footprint(thing, seen):
    """Bytes of thing and all it reaches that seen (ids) doesn't hold yet; seen takes them."""
    total, stack = 0, [thing]
    while stack:
        item = stack.pop()
        if id(item) in seen or isinstance(item, UNSIZED):
            continue
        seen.add(id(item))
        total += sys.getsizeof(item)
        stack.extend(gc.get_referents(item))
    return total


def breakdown(archive, journal=None, seen=None):
    """{structure: bytes} of the archive's fields (states split into those waiting to be written and the rest) and the
    journal's unwritten rows by table. seen: takes the ids of everything sized."""
    seen = set() if seen is None else seen
    seen.add(id(archive.states.connection))
    names = [f.name for f in dataclasses.fields(archive)]
    parts = {name: getattr(archive, name) for name in (*FIRST, *(n for n in names if n not in FIRST and n != "states"))}
    parts |= {"states waiting": archive.states.waiting, "states": archive.states}
    if journal is not None:
        seen |= {id(journal.archive), id(journal.connection), id(journal.emulator)}
        parts |= {f"journal {table}": rows for table, rows in journal.rows.items()} | {"journal rest": journal}
    return {name: footprint(part, seen) for name, part in parts.items()}


def rest_by_type(seen):
    """{type name: bytes} of every other object Python's collector tracks, each with what only it reaches."""
    seen.add(id(seen))
    sizes = {}
    for thing in gc.get_objects():
        sizes[type(thing).__name__] = sizes.get(type(thing).__name__, 0) + footprint(thing, seen)
    return {f"other {name}": size for name, size in sizes.items()}


def own_gigabytes():
    """This process's own (anonymous) resident memory: what its scope is charged, without mapped files."""
    status = dict(line.split(":") for line in open("/proc/self/status") if ":" in line)
    return int(status["RssAnon"].split()[0]) * 1024 / 1e9


def per_row(before, after, rows):
    """Bytes per row of each structure's growth from before to after ({} for none), largest first, with their total."""
    grown = {name: (size - before.get(name, 0)) / rows for name, size in after.items()}
    return dict(sorted(grown.items(), key=lambda item: -item[1])) | {"total": sum(grown.values())}


def table(sizes, floor=1):
    return "\n".join(f"  {name:28s}{size:10.0f}" for name, size in sizes.items() if abs(size) >= floor)


if __name__ == "__main__":
    import go_explore
    from journal import Journal

    explore_chunk, write, offer, start, samples = go_explore.explore_chunk, Journal.write, go_explore.Archive.offer, {}, []
    trim = lambda: ctypes.CDLL("libc.so.6").malloc_trim(0)
    say = lambda text: print(f"main memory: {text}", file=sys.stderr, flush=True)

    def sized(archive, journal=None):
        seen = set()
        return breakdown(archive, journal, seen) | rest_by_type(seen)

    def sampled_offer(archive, *args, **kwargs):
        if len(archive.places) % 500 == 0 and (not samples or samples[-1][0] != len(archive.places)):
            samples.append((len(archive.places), own_gigabytes()))
        return offer(archive, *args, **kwargs)

    def chunk(explorer, args, run_dir):
        start.update(sizes=sized(explorer.archive), rows=len(explorer.archive.places))
        explore_chunk(explorer, args, run_dir)
        say(f"resident {own_gigabytes():.3f} GB when the chunk ended")
        trim()
        say(f"resident {own_gigabytes():.3f} GB after malloc_trim")
        compact = go_explore.compacted(explorer.archive, explorer.connection, explorer.settings, explorer.emulator, args.keep_saves, explorer.hold, args.keep_from)
        saves = len(compact.places)
        say(f"compacted to {saves} saves, {len(compact.folded)} folded, {len(compact.known)} known; bytes per save by structure:\n"
            f"{table(per_row({}, breakdown(compact), saves), floor=20)}")

    def measured_write(journal, frames):
        archive = journal.archive
        rows = len(archive.places) - start["rows"]
        live = sum(1 for i in range(start["rows"], len(archive.places)) if archive.active[i])
        quarters = [samples[k * (len(samples) - 1) // 4] for k in range(5)]
        slopes = [round((b[1] - a[1]) * 1e9 / (b[0] - a[0])) for a, b in zip(quarters, quarters[1:])]
        if tracemalloc.is_tracing():  # python -X tracemalloc -m checks.main_memory ...: every allocation Python made, by line
            top = tracemalloc.take_snapshot().statistics("lineno")
            say(f"Python allocated {sum(t.size for t in top) / max(rows, 1):.0f} bytes per row, most at:\n" + "\n".join(
                f"  {t.size / max(rows, 1):8.0f}  {t.traceback}" for t in top[:15]))
        trim()
        say(f"before the facts are written, malloc_trim: resident {samples[-1][1]:.3f} -> {own_gigabytes():.3f} GB")
        say(f"{rows} rows added ({live} still live), {len(archive.index)} places, {len(archive.folded)} folded, {len(archive.known)} known, "
            f"{len(journal.rows['tries'])} tries; resident {samples[0][1]:.3f} -> {samples[-1][1]:.3f} GB, by quarter of the rows "
            f"{slopes} bytes per row; "
            f"bytes per row by structure:\n{table(per_row(start['sizes'], sized(archive, journal), max(rows, 1)), floor=20)}")
        write(journal, frames)

    go_explore.explore_chunk, Journal.write, go_explore.Archive.offer = chunk, measured_write, sampled_offer
    go_explore.main()
