"""
Copies in a run's own facts: its playing saves grouped by area and by where the camera sits against the game's map
labels (camera x - 256 * map col, camera y - 240 * map row, in whole screens, relative to the run's first save), so a
second copy of a room shows as a second group. Labels are grading only.
Usage: python checks/copies/live_census.py <facts database> [run id, default the last]
"""
import sqlite3
import sys
from collections import Counter

if __name__ == "__main__":
    db = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
    run = int(sys.argv[2]) if len(sys.argv) > 2 else db.execute("SELECT max(id) FROM runs").fetchone()[0]
    rows = db.execute("""SELECT s.row, s.x - 256 * l.map_x, s.y - 240 * l.map_y, l.area, t.died FROM saves s
                         JOIN labels l ON l.run = s.run AND l.row = s.row LEFT JOIN tries t ON t.run = s.run AND t.try = s.found_by
                         WHERE s.run = ? AND l.game_mode = 3 AND s.x IS NOT NULL ORDER BY s.row""", (run,)).fetchall()
    if not rows:
        sys.exit(f"run {run}: no playing saves")
    _, x0, y0, _, _ = rows[0]
    groups = Counter((area, round((x - x0) / 256), round((y - y0) / 240)) for _, x, y, area, _ in rows)
    deaths = db.execute("SELECT count(*), sum(died) FROM tries WHERE run = ?", (run,)).fetchone()
    # a horizontal room's camera sits up to a screen either side of the map column's: x groups -1, 0, 1 are one frame
    main = sum(n for (area, gx, gy), n in groups.items() if abs(gx) <= 1 and gy == 0)
    print(f"run {run}: {len(rows)} playing saves, {deaths[0]} tries ({deaths[1]} died); in the first save's frame "
          f"{main}, elsewhere {len(rows) - main}")
    for area in sorted({a for a, _, _ in groups}):
        mine = {k: n for k, n in groups.items() if k[0] == area}
        _, mx, my = max(mine, key=mine.get)
        far = sum(n for (_, gx, gy), n in mine.items() if abs(gx - mx) > 1 or abs(gy - my) > 1)
        print(f"area {area}: {sum(mine.values())} saves, {far} more than a screen from its commonest frame")
    for key, n in groups.most_common(12):
        print(f"  area {key[0]}, {key[1]:+} screens x, {key[2]:+} screens y: {n}")
