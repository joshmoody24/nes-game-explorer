import re
from pathlib import Path

import pytest

NOTES = sorted(Path(__file__).resolve().parent.parent.glob("*.md"))


@pytest.mark.parametrize("note", NOTES, ids=lambda note: note.name)
def test_no_merge_conflict_is_left_in_the_notes(note):
    """Many agents append to these files at once; a leftover marker got to main twice on Dec 22."""
    assert not re.search(r"^(<{7}|\|{7}|>{7})( |$)|^={7}$", note.read_text(), re.MULTILINE)
