import pickle
import zlib

import numpy as np

import facts
from checks import export_saves


def test_an_export_keeps_its_rows_and_fails_on_an_empty_cell(tmp_path, monkeypatch, capsys):
    src = facts.connect(tmp_path / "src.sqlite")
    run = facts.new_run(src, "a run", name="run")
    blob = lambda missiles: np.array([missiles], "<f8").tobytes()
    with src:
        src.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 0, 0, '4217')", (run,))
        facts.append(src, "saves", {"run": [run] * 3, "row": [0, 1, 2], "parent": [None, 0, 1], "hoarding": [0] * 3, "tail": [b"\x01"] * 3,
                                    "route_from": [None, 0, 7], "supplies": [blob(5), blob(0), blob(0)], "place": ["('scroll', 1, 0, 1, 0)"] * 3})
        src.execute("INSERT INTO tallies (run, at_frames, tally, evidence) VALUES (?, 9, x'01', ?)", (run, zlib.compress(pickle.dumps({"supply_verdicts": "answers"}))))
        facts.create(src, "labels")
        src.executemany("INSERT INTO labels (run, row, area, map_y, map_x) VALUES (?, ?, 2, 29, 8)", [(run, r) for r in range(3)])
    out = tmp_path / "out.sqlite"
    monkeypatch.setattr("sys.argv", ["export_saves", str(tmp_path / "src.sqlite"), str(out), str(run), "--all", "2,29,8", "--rich", "2,29,9"])
    try:
        exec(open(export_saves.__file__).read(), {"__name__": "__main__", "__file__": export_saves.__file__})
        raise AssertionError("an empty cell must fail")
    except SystemExit as stop:
        assert "cell (2, 29, 9)" in str(stop)
    assert "without a whole route 1" in capsys.readouterr().out
    dst = facts.connect(out)
    assert [tail for tail, in dst.execute("SELECT tail FROM saves ORDER BY row")] == [b"\x01", b"\x01\x01", None]
    new = dst.execute("SELECT max(run) FROM saves").fetchone()[0]
    assert dst.execute("SELECT row, place FROM saves WHERE run = ? ORDER BY row", (new,)).fetchall() == [(k, "('scroll', 1, 0, 1, 0)") for k in range(3)]
    assert facts.evidence(dst, new) == {"supply_verdicts": "answers"}
