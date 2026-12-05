"""
Walks a save's parent chain in a run's facts back to the root, printing the links where the camera's offset from the
game's own map position (x - 256 * map col, y - 240 * map row, the labels' grading lens) shifts by more than a
screen: where a copy's offset first appears. --all prints every link.
Usage: python checks/copies/ancestry.py <run id> <row> [--all] [database]
"""
import sqlite3
import sys

COLUMNS = ("row", "x", "y", "place", "chunk", "parent", "found_by", "found_at_frames", "area", "map_y", "map_x",
           "game_mode", "energy", "pool", "start", "died", "tail")

if __name__ == "__main__":
    run, row = int(sys.argv[1]), int(sys.argv[2])
    every = "--all" in sys.argv
    rest = [a for a in sys.argv[3:] if a != "--all"]
    db = sqlite3.connect(f"file:{rest[0] if rest else 'runs/explorer.sqlite'}?mode=ro", uri=True)
    chain = []
    while row is not None:
        values = db.execute("""SELECT s.row, s.x, s.y, s.place, s.chunk, s.parent, s.found_by, s.found_at_frames,
                                      l.area, l.map_y, l.map_x, l.game_mode, l.energy, t.pool, t.start, t.died,
                                      length(s.tail)
                               FROM saves s LEFT JOIN labels l ON l.run = s.run AND l.row = s.row
                               LEFT JOIN tries t ON t.run = s.run AND t.try = s.found_by
                               WHERE s.run = ? AND s.row = ?""", (run, row)).fetchone()
        if values is None:
            break
        save = dict(zip(COLUMNS, values))
        chain.append(save)
        row = save["parent"] if save["parent"] != save["row"] else None
    chain.reverse()

    def offset(save):
        if save["x"] is None or save["map_x"] is None:
            return None
        return save["x"] - 256 * save["map_x"], save["y"] - 240 * save["map_y"]

    def show(save, note=""):
        print(f"{note:>18} row {save['row']:8} camera ({save['x']}, {save['y']}) offset {offset(save)} chunk {save['chunk']} "
              f"area {save['area']} map ({save['map_y']}, {save['map_x']}) mode {save['game_mode']} energy {save['energy']} "
              f"| try {save['found_by']} {save['pool']} died {save['died']} tail {save['tail']} at {save['found_at_frames']:,}")
    print(f"{len(chain)} saves from the root")
    for before, after in zip(chain, chain[1:]):
        a, b = offset(before), offset(after)
        shift = None if a is None or b is None else (b[0] - a[0], b[1] - a[1])
        if every or (shift and (abs(shift[0]) > 256 or abs(shift[1]) > 240)) or before["area"] != after["area"]:
            show(before, "")
            show(after, f"shift {shift}")
