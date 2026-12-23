"""tools/lanes (lanes.py): its stale-code refusal, its job queue, its memory reading; and metroid.score's escape."""
import json
import subprocess
import threading

import lanes
from metroid.score import START_ROOMS, escape_frames


def git(repo, *arguments):
    return subprocess.run(["git", "-C", str(repo), *arguments], check=True, capture_output=True, text=True).stdout.strip()


def commit(repo, message):
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def test_a_job_on_code_without_a_required_fix_is_refused(tmp_path):
    git(tmp_path, "init", "-q")
    before, fix, after = (commit(tmp_path, message) for message in ("before", "the fix", "after"))
    required = {fix: "start item trap fix"}
    assert lanes.missing_fixes(before, tmp_path, required) == [f"{fix} (start item trap fix)"]
    assert lanes.missing_fixes(after, tmp_path, required) == lanes.missing_fixes(fix, tmp_path, required) == []
    assert lanes.missing_fixes("no-such-commit", tmp_path, required)  # unknown code is refused too


def test_an_unknown_commit_is_named_not_called_one_lacking_fixes(tmp_path):
    git(tmp_path, "init", "-q")
    known = commit(tmp_path, "known")
    assert lanes.unknown_commits([known, "no-such-commit"], tmp_path) == ["no-such-commit"]


def test_a_job_whose_run_died_before_its_code_folder_still_reports_its_result(tmp_path, monkeypatch):
    """kill_leftovers runs in runs/<name>/code; with no such folder its FileNotFoundError hid the result line."""
    monkeypatch.setattr(lanes, "REPO", tmp_path)
    monkeypatch.delenv("WAIT_FOR_MEMORY", raising=False)
    monkeypatch.setattr(lanes, "unknown_commits", lambda refs: [])
    monkeypatch.setattr(lanes, "missing_fixes", lambda code: [])
    popen, waits = subprocess.Popen, []
    monkeypatch.setattr(lanes.subprocess, "Popen", lambda *a, env, **k: waits.append(env["WAIT_FOR_MEMORY"]) or popen(["false"]))
    ran = []
    monkeypatch.setattr(lanes.subprocess, "run", lambda command, cwd, **k: ran.append(cwd) or subprocess.CompletedProcess(command, 0, "", ""))
    folder = tmp_path / "bench"
    folder.mkdir()
    bench = {"folder": folder, "settings": {"code": "x", "flags": []}, "frames": 10, "memory": "1G", "minutes": 1, "write_gb": 1,
             "score_at": [10], "purpose": "test"}
    lanes.run_job(bench, "j1 7")
    assert ran == [tmp_path] and waits == ["1"]  # the score only
    assert "j1 seed=7" in (folder / "results.txt").read_text()


def test_this_code_holds_every_required_fix():
    """Each entry names a real commit, and nothing merged since dropped one."""
    assert lanes.missing_fixes("HEAD") == []


def test_lanes_take_each_job_exactly_once(tmp_path):
    jobs = tmp_path / "jobs.txt"
    jobs.write_text("".join(f"job{k} {k}\n" for k in range(200)) + "\n")
    taken, lock = [], threading.Lock()

    def lane():
        while (line := lanes.next_job(jobs)) is not None:
            with lock:
                taken.append(line)
    threads = [threading.Thread(target=lane) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(taken) == sorted(f"job{k} {k}" for k in range(200)) and jobs.read_text() == ""


def test_peak_memory_reads_the_chunks_run_py_moved_to_metrics(tmp_path):
    """The bench copies read only c*/metrics.jsonl, but run.py moves older chunks' files to metrics/."""
    resources = lambda gb: json.dumps({"resources": {"peak memory GB": gb}}) + "\n"
    (tmp_path / "metrics").mkdir()
    (tmp_path / "metrics" / "c01.jsonl").write_text('{"frames": 1}\n' + resources(5.5))
    (tmp_path / "c02").mkdir()
    (tmp_path / "c02" / "metrics.jsonl").write_text(resources(3.1))
    assert lanes.peak_memory_gb(tmp_path) == 5.5
    assert lanes.peak_memory_gb(tmp_path / "missing") is None


def test_escape_is_the_first_room_past_the_start_rooms():
    class Evidence:
        cells = {(0, 14, x): 100 * x for x in range(1, START_ROOMS + 1)}
    assert escape_frames(Evidence) is None
    Evidence.cells |= {(0, 13, 3): 5000, (0, 12, 3): 7000}
    assert escape_frames(Evidence) == 5000


def test_a_runs_milestones_are_the_screenshots_go_explore_saved_in_kept_and_moved_chunks(tmp_path):
    for shot in ("milestones/kraid-killed-900.png", "c07/milestones/ridley-killed-2000.png", "c07/milestones/kraid-killed-900.state"):
        (tmp_path / shot).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / shot).write_bytes(b"")
    assert lanes.milestones(tmp_path) == "kraid-killed-900,ridley-killed-2000"
    assert lanes.milestones(tmp_path / "missing") == "-"


def test_a_job_refused_for_its_writes_goes_back_on_the_list_and_ends_its_lane(tmp_path, monkeypatch):
    (tmp_path / "jobs.txt").write_text("a 1\nb 2\n")
    def refused(bench, line):
        raise lanes.Refused
    monkeypatch.setattr(lanes, "run_job", refused)
    lanes.lane({"folder": tmp_path})
    assert (tmp_path / "jobs.txt").read_text() == "a 1\nb 2\n"
