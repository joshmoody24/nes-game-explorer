"""Small shell tools in tools/."""
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

WAITPID = Path(__file__).resolve().parent.parent / "tools" / "waitpid"


def test_waitpid_returns_when_that_process_ends_then_prints_the_files_tail(tmp_path):
    log = tmp_path / "log"
    log.write_text("".join(f"line {i}\n" for i in range(30)))
    sleeper = subprocess.Popen(["sleep", "1"])
    threading.Thread(target=sleeper.wait).start()  # reaped, as another's process would be: a zombie still answers to its pid
    started = time.monotonic()
    waited = subprocess.run([WAITPID, str(sleeper.pid), str(log), "2"], capture_output=True, text=True, timeout=30)
    assert time.monotonic() - started >= 0.9 and sleeper.poll() is not None
    assert waited.returncode == 0 and waited.stdout == "line 28\nline 29\n"


def test_waitpid_on_a_process_already_gone_says_so_and_still_prints(tmp_path):
    (tmp_path / "log").write_text("done\n")
    gone = subprocess.Popen(["true"])
    gone.wait()
    waited = subprocess.run([WAITPID, str(gone.pid), str(tmp_path / "log")], capture_output=True, text=True, timeout=30)
    assert waited.stdout == "done\n" and "already gone" in waited.stderr


def test_supervise_giving_up_on_a_stuck_run_says_so_in_its_report_file(tmp_path):
    (tmp_path / "run.py").write_text("import sys; sys.exit(5)\n")  # run.MEMORY_STUCK
    report = tmp_path / "MARK.txt"
    supervise = WAITPID.with_name("supervise")
    ended = subprocess.run([shutil.which("bash"), str(supervise), "OC9"], capture_output=True, text=True, timeout=30, cwd=tmp_path,
                           env={"PATH": f"{Path(sys.executable).parent}:/usr/bin:/bin", "REPORT_TO": str(report)})
    assert ended.returncode == 5
    assert report.read_text().startswith("supervise: OC9 stopped for memory again right after a restart; giving up")


def test_dev_leaves_no_shell_folder_behind(tmp_path):
    subprocess.run([WAITPID.with_name("dev"), "true"], check=True, timeout=120, env={**os.environ, "TMPDIR": str(tmp_path)})
    assert list(tmp_path.iterdir()) == []
