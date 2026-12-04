import numpy as np

import facts
from viewer.queries import appeared


def test_appeared_is_no_later_than_any_later_rows_first_try():
    starts = np.array([0, 2, 1, 2, 4])  # tries in order: the save each started from
    by = appeared(starts, rows=6, resumed=np.array([0]))
    assert by.tolist() == [0, 1, 1, 4, 4, 5]  # row 5 was never tried: it appears at the end


def test_facts_append_leaves_missing_columns_null(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    facts.append(connection, "tries", {"try": [0, 1], "start": [5, 6], "frames_at_end": [200, 400], "new_places": [0, 3]})
    assert connection.execute("SELECT try, start, pool, died, new_places FROM tries").fetchall() == [(0, 5, None, None, 0), (1, 6, None, None, 3)]
