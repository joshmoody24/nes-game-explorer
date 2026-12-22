"""tools/capped wraps every long job: a stop sent to it reaches the job, and a job it capped says so."""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

CAPPED = Path(__file__).resolve().parent.parent / "tools" / "capped"
STOPS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
JOB = '''
import signal, sys, time
from pathlib import Path
for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
    if signal.getsignal(number) is not signal.SIG_IGN:  # as Python itself leaves an ignored INT ignored
        signal.signal(number, lambda got, _: (Path(sys.argv[1]).write_text(str(got)), sys.exit(0)))
Path(sys.argv[2]).touch()
time.sleep(60)
'''


def heeding_stops():
    """nohup and a script's & ignore INT or HUP for all they start, this suite among them."""
    for stop in STOPS:
        signal.signal(stop, signal.SIG_DFL)


@pytest.mark.parametrize("stop", STOPS)
def test_a_stop_sent_to_capped_reaches_its_job_and_capped_ends_by_it(tmp_path, stop):
    """INT never arrived: bash starts a script's & jobs with INT ignored."""
    (tmp_path / "job.py").write_text(JOB)
    got, ready = tmp_path / "got", tmp_path / "ready"
    wrapper = subprocess.Popen([str(CAPPED), "1G", sys.executable, str(tmp_path / "job.py"), str(got), str(ready)],
                               preexec_fn=heeding_stops)
    try:
        while not ready.exists():
            assert wrapper.poll() is None
            time.sleep(0.05)
        wrapper.send_signal(stop)
        assert wrapper.wait(20) == -stop and got.read_text() == str(int(stop))
    finally:
        if wrapper.poll() is None:
            wrapper.kill()


@pytest.mark.slow  # the kernel throttles the worker past MemoryHigh for some 20 s before the kill
def test_capped_says_when_a_worker_of_its_job_was_killed_at_the_memory_cap(tmp_path):
    """Only a job ending with status 137 was reported; a worker's kill stops the whole scope with another status."""
    worker = f'{sys.executable} -c "bytearray(400 * 2**20)"'
    report = tmp_path / "MARK.txt"
    capped = subprocess.run([str(CAPPED), "100M", "bash", "-c", f"{worker}; sleep 60"], capture_output=True, text=True,
                            timeout=55, env=os.environ | {"REPORT_TO": str(report)})
    assert capped.returncode != 0
    assert "a process was killed for memory (the 100M cap" in capped.stderr, capped.stderr
    assert report.read_text() == capped.stderr.splitlines()[-1] + "\n"


def test_a_job_stopped_at_the_time_cap_says_so_in_one_line_of_its_report_file(tmp_path):
    """OC2 died at its 900-minute cap (Dec 19) and only its log's last line said so: nobody read it for hours."""
    report = tmp_path / "results.txt"
    report.write_text("earlier line\n")
    capped = subprocess.run([str(CAPPED), "1G", "sleep", "60"], capture_output=True, text=True, timeout=55, cwd=tmp_path,
                            env=os.environ | {"LONG": "OC2 power-on", "LONG_MINUTES": "0.05", "REPORT_TO": str(report)})
    assert capped.returncode != 0
    earlier, line = report.read_text().splitlines()
    assert line.startswith("capped: OC2 power-on: stopped at the 0.05-minute cap") and line in capped.stderr


def test_a_job_that_ends_by_itself_passes_its_status_through_and_capped_says_nothing():
    capped = subprocess.run([str(CAPPED), "1G", "bash", "-c", "echo out; exit 3"], capture_output=True, text=True, timeout=60)
    assert (capped.returncode, capped.stdout, capped.stderr) == (3, "out\n", "")
