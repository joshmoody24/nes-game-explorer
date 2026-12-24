"""
Saves of a run worth keeping past its facts (read-only on the source): each source run's chosen saves as a run of their
own in a new facts file, with their whole routes (none for a save whose route the source doesn't hold whole: counted), stored states, labels, every hoard list (each save keeps its own),
the run's tally and what its judges answered, anchors and acquisitions (rows left out: they're the source's row numbers), and the state dictionaries.

Chosen: every save in the cells given with "all" (with or without a state), and in the cells given with "rich", the
Pareto front in (missiles 4217, energy 263) of the live saves plus the next richest, up to RICH per cell.

Usage: python -m checks.export_saves <source facts> <out facts> <run id>... --all a,y,x ... --rich a,y,x ...
e.g. gen16: python -m checks.export_saves runs/explorer.sqlite runs/exports/gen16-kraid.sqlite 483 484 \\
         --all 2,29,8 --rich 2,29,9 2,29,10 2,27,9 2,28,9 2,28,8
"""
import os
import sys

import facts
import hoard

RICH = 60


def chosen(src, run, all_cells, rich_cells):
    """(rows, {cell: how many of them})."""
    for table in ("saves", "labels"):
        facts.unpacked(src, run, table)
    lists = dict(src.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
    rows, rich, per_cell = [], {}, {}
    for row, a, y, x, live, hoarding, blob in src.execute(
            "SELECT s.row, l.area, l.map_y, l.map_x, t.row IS NOT NULL, s.hoarding, s.supplies FROM saves s JOIN labels l USING (run, row) "
            "LEFT JOIN states t USING (run, row) WHERE s.run = ?", (run,)):
        if (a, y, x) in all_cells:
            rows.append(row)
            per_cell[(a, y, x)] = per_cell.get((a, y, x), 0) + 1
        elif (a, y, x) in rich_cells and live:
            held = hoard.holdings_by_byte(lists.get(hoarding, ""), blob)
            rich.setdefault((a, y, x), []).append((held.get("4217") or 0, held.get("263") or 0, row))
    for cell, saves in rich.items():
        saves.sort(reverse=True)
        front, best = [], -1
        for m, e, row in saves:
            if e > best:
                front.append(row)
                best = e
        picked = list(dict.fromkeys(front + [row for *_, row in sorted(saves, key=lambda s: -(s[0] * 10 + s[1]))]))[:RICH]
        rows += picked
        per_cell[cell] = len(picked)
    return rows, per_cell


def route(src, run, row):
    try:
        return facts.buttons(src, run, row)
    except LookupError:
        return None


def export(src, dst, run, rows):
    name = src.execute("SELECT name FROM runs WHERE id = ?", (run,)).fetchone()[0]
    new = facts.new_run(dst, f"{name}'s saves kept past its facts ({len(rows)})", name=f"{name}-kept", parent_run=None)
    cols = [r[1] for r in src.execute("PRAGMA table_info(saves)")]
    with dst:
        dst.executemany("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, ?, ?, ?)",
                        [(new, *h) for h in src.execute("SELECT id, at_frames, list FROM hoardings WHERE run = ?", (run,))])
        for k, row in enumerate(rows):
            save = dict(zip(cols, src.execute("SELECT * FROM saves WHERE run = ? AND row = ?", (run, row)).fetchone()))
            facts.append(dst, "saves", {"run": [new], "row": [k], "chunk": [0], "place": [save["place"]], "x": [save["x"]], "y": [save["y"]],
                                        "tail": [route(src, run, row)], "supplies": [save["supplies"]],
                                        "hoarding": [save["hoarding"]], "player_x": [save["player_x"]], "player_y": [save["player_y"]],
                                        "respawned": [save["respawned"]], "found_at_frames": [save["found_at_frames"]], "look": [save["look"]]})
            state = src.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, row)).fetchone()
            if state:
                dst.execute("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", (new, k, state[0]))
            label = src.execute("SELECT area, map_y, map_x, energy, game_mode FROM labels WHERE run = ? AND row = ?", (run, row)).fetchone()
            if label:
                facts.append(dst, "labels", {name: [value] for name, value in zip(facts.TABLES["labels"], (new, k, *label))})
        evidence = "evidence" if facts.evidence(src, run) else "NULL"  # older facts have no such column
        for tally in src.execute(f"SELECT tally, {evidence} FROM tallies WHERE run = ?", (run,)).fetchall():
            dst.execute("INSERT INTO tallies (run, at_frames, tally, evidence) VALUES (?, 0, ?, ?)", (new, *tally))
        dst.executemany("INSERT OR IGNORE INTO anchors (run, look, origin, at_frames) VALUES (?, ?, ?, 0)",
                        [(new, l, o) for l, o in src.execute("SELECT look, origin FROM anchors WHERE run = ? ORDER BY rowid", (run,))])
        dst.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, NULL, ?, ?, ?)",
                        [(new, *a) for a in src.execute("SELECT byte, value, at_frames FROM acquisitions WHERE run = ? ORDER BY rowid", (run,))])
    return new


if __name__ == "__main__":
    args = sys.argv[1:]
    source, out = args[0], args[1]
    runs = [int(a) for a in args[2:args.index("--all")]]
    cells = lambda flag, stop: {tuple(int(v) for v in c.split(",")) for c in args[args.index(flag) + 1:stop]}
    all_cells, rich_cells = cells("--all", args.index("--rich")), cells("--rich", len(args))
    src = facts.reader(source)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    dst = facts.connect(out)
    with dst:
        dst.executemany("INSERT OR IGNORE INTO dictionaries (id, trained_at, data) VALUES (?, ?, ?)", src.execute("SELECT id, trained_at, data FROM dictionaries"))
    empty, cells_found = [], {}
    for run in runs:
        rows, per_cell = chosen(src, run, all_cells, rich_cells)
        new = export(src, dst, run, rows)
        print(f"run {run}: {len(rows)} saves as run {new} of {out}, per cell {per_cell}; with states "
              f"{dst.execute('SELECT count(*) FROM states WHERE run = ?', (new,)).fetchone()[0]}, without a whole route "
              f"{dst.execute('SELECT count(*) FROM saves WHERE run = ? AND tail IS NULL', (new,)).fetchone()[0]}", flush=True)
        empty += [f"run {run}"] if not rows else []
        for cell, n in per_cell.items():
            cells_found[cell] = cells_found.get(cell, 0) + n
    empty += [f"cell {cell}" for cell in sorted(all_cells | rich_cells) if not cells_found.get(cell)]
    if empty:
        sys.exit(f"exported nothing for {empty}")
