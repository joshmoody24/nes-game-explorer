"""
Copies of the start corridor (area 0, map row 14, cols 1-10, playing) in a run's facts: saves grouped by their
dead-reckoned camera offset from the main copy. The corridor is one screen tall, so a copy shows as another camera y;
x is compared as x - 256 * map col, in whole screens. For each copy: saves, live saves, chunks, pools of the finding
tries, and its first save.
Usage: python checks/copies/census.py <run id> [database]
"""
import sqlite3
import sys
from collections import Counter, defaultdict

CORRIDOR = "l.area = 0 AND l.map_y = 14 AND l.game_mode = 3 AND l.map_x BETWEEN 1 AND 10"

if __name__ == "__main__":
    run = int(sys.argv[1])
    database = sys.argv[2] if len(sys.argv) > 2 else "runs/explorer.sqlite"
    db = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    rows = db.execute(f"""SELECT s.row, s.x, s.y, l.map_x, s.chunk, s.found_by, s.found_at_frames, s.parent,
                                 t.pool, r.row IS NULL
                          FROM saves s JOIN labels l ON l.run = s.run AND l.row = s.row
                          LEFT JOIN tries t ON t.run = s.run AND t.try = s.found_by
                          LEFT JOIN retirements r ON r.run = s.run AND r.row = s.row
                          WHERE s.run = ? AND s.y IS NOT NULL AND {CORRIDOR}""", (run,)).fetchall()
    copies = defaultdict(list)
    for row in rows:
        _, x, y, map_x = row[:4]
        copies[(round((x - 256 * map_x) / 256), y)].append(row)
    main_key = max(copies, key=lambda k: len(copies[k]))
    print(f"run {run}: {len(rows)} corridor saves; main copy (x screens, y) {main_key}")
    for key, members in sorted(copies.items(), key=lambda kv: -len(kv[1])):
        first = min(members, key=lambda r: (r[6], r[0]))
        print(f"{key[0] - main_key[0]:+3} screens x, {key[1] - main_key[1]:+6} px y: {len(members):7} saves, "
              f"{sum(r[9] for r in members):6} live; chunks {dict(sorted(Counter(r[4] for r in members).items()))}; "
              f"pools {dict(Counter(r[8] for r in members).most_common(4))}; "
              f"first row {first[0]} (found by try {first[5]} at {first[6]:,} frames, parent {first[7]})")
