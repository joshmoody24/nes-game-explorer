"""tools/breaks.py finds the breaks that tests miss, and never says so without having tried."""
import subprocess
import sys
from pathlib import Path

import pytest

BREAKS = Path(__file__).resolve().parent.parent / "tools/breaks.py"
CODE = "def grown(size):\n    return size > 3\n"
STRONG = "assert code.grown(4) and code.grown(3) is False"


@pytest.fixture
def broken(tmp_path):
    """What breaks.py says of a branch that added CODE, with this check of it: (exit status, its words)."""
    git = lambda *args: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=tmp_path, check=True, capture_output=True)

    def said(check, code=CODE):
        git("init", "--quiet", "--initial-branch=main")
        git("commit", "--quiet", "--allow-empty", "-m", "before")
        git("checkout", "--quiet", "-b", "branch")
        (tmp_path / "code.py").write_text(code)
        git("add", "code.py")
        git("commit", "--quiet", "-m", "after")
        ran = subprocess.run([sys.executable, BREAKS, "main", "--", sys.executable, "-c", f"import code; {check}"], cwd=tmp_path, capture_output=True, text=True)
        assert (tmp_path / "code.py").read_text() == code and git("status", "--porcelain").stdout == b""
        return ran.returncode, ran.stdout + ran.stderr
    return said


def test_a_break_nobody_notices_is_named(broken):
    status, said = broken("assert code.grown(9)")
    assert status == 1 and "MISSED code.py:2: size > 3  ->  (size >= 3)" in said and "1 of 2 breaks noticed" in said


def test_a_check_that_notices_all_passes(broken):
    assert broken(STRONG) == (0, "2 of 2 breaks noticed (2 possible)\n")


@pytest.mark.parametrize("check, code, why", [("assert False", CODE, "fail before anything is broken:\nTraceback"), ("", "size = 3\n", "nothing to break")])
def test_nothing_tried_is_never_a_pass(broken, check, code, why):
    status, said = broken(check, code)
    assert status == 1 and why in said
