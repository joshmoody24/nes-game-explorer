"""tools/no-conflict-markers in a repository of its own: what it lets through, what it refuses."""
import shutil
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent.parent / "tools" / "no-conflict-markers"
MARKED = f"text\n{'|' * 7} parent of 1234567\nmore\n"


@pytest.fixture
def git(tmp_path):
    def run(*command):
        return subprocess.run(["git", "-C", tmp_path / "work", "-c", "user.name=t", "-c", "user.email=t@t", *command], capture_output=True, text=True)
    for folder in ("work", "remote"):
        subprocess.run(["git", "init", "-q", "-b", "main", *["--bare"] * (folder == "remote"), tmp_path / folder], check=True)
    for name in ("pre-commit", "pre-push"):
        shutil.copy(HOOK, tmp_path / "work" / ".git" / "hooks" / name)
    run("remote", "add", "there", str(tmp_path / "remote"))
    (tmp_path / "work" / "notes.md").write_text("Heading\n=======\n")
    run("add", "-A")
    assert run("commit", "-m", "fine").returncode == 0 and run("push", "there", "main").returncode == 0
    (tmp_path / "work" / "notes.md").write_text(MARKED)
    run("add", "-A")
    return run


def test_a_commit_with_a_marker_is_refused_and_the_file_named(git):
    refused = git("commit", "-m", "marked")
    assert refused.returncode != 0 and "notes.md:2:" in refused.stderr


def test_so_is_a_push_of_one_that_no_commit_hook_saw_but_a_branch_can_be_deleted(git):
    git("commit", "--no-verify", "-m", "marked, as a rebase would")
    refused = git("push", "there", "main", "main:other")
    assert refused.returncode != 0 and "notes.md:2:" in refused.stderr
    assert git("push", "there", "HEAD~1:refs/heads/old").returncode == 0 and git("push", "there", ":old").returncode == 0
