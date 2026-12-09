import numpy as np

import facts
from checks import export_saves


def test_an_export_keeps_its_rows_floors_and_fails_on_an_empty_cell(tmp_path, monkeypatch):
    """Exported saves lose their parents: a --hold resume from them would hold them to the full hold."""
    src = facts.connect(tmp_path / "src.sqlite")
    run = facts.new_run(src, "a run", name="run")
    blob = lambda missiles: np.array([missiles], "<f8").tobytes()
    with src:
        src.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 0, 0, '4217')", (run,))
        facts.update_run(src, run, settings={"flags": ["--workers", "2", "--possessions"]})
        facts.append(src, "saves", {"run": [run] * 3, "row": [0, 1, 2], "parent": [None, 0, 1], "hoarding": [0] * 3, "tail": [b"\x01"] * 3,
                                    "route_from": [None, 0, 1], "supplies": [blob(5), blob(0), blob(0)], "place": ["('scroll', 1, 0, 1, 0)"] * 3})
        src.executemany("INSERT INTO labels (run, row, area, map_y, map_x) VALUES (?, ?, 2, 29, 8)", [(run, r) for r in range(3)])
        src.execute("INSERT INTO floors (run, row, byte, amount) VALUES (?, 1, 4217, 0)", (run,))  # spent past a door
    out = tmp_path / "out.sqlite"
    monkeypatch.setattr("sys.argv", ["export_saves", str(tmp_path / "src.sqlite"), str(out), str(run), "--all", "2,29,8", "--rich", "2,29,9"])
    try:
        exec(open(export_saves.__file__).read(), {"__name__": "__main__", "__file__": export_saves.__file__})
        raise AssertionError("an empty cell must fail")
    except SystemExit as stop:
        assert "cell (2, 29, 9)" in str(stop)
    dst = facts.connect(out)
    new = dst.execute("SELECT max(run) FROM saves").fetchone()[0]
    assert facts.started_with(dst, new, "possessions") and not facts.started_with(dst, new, "doubling")  # spelled as the run they come from
    assert dst.execute("SELECT row, byte, amount FROM floors WHERE run = ? ORDER BY row", (new,)).fetchall() == [(1, 4217, 0.0), (2, 4217, 0.0)]
