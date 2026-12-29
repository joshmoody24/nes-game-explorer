"""
Runs as root on a rented machine from its first minute, and switches it off (which ends it: it was started that way) when
- no job of the queue ran for a while, or
- the time in ~/explorer/closes has come: what the day's money allows, sooner if someone writes a sooner time there, or if
  Amazon takes the machine away (two minutes' notice).
job_queue.CLOSING_SECONDS before that it stops the jobs, so that their files can still be fetched. It needs nothing else of
this repo, because whoever starts the machine sends this file along by itself.

    python3 guard.py <user> <idle seconds> <seconds to keep for the files>
"""
import contextlib
import json
import pwd
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

LOOK_SECONDS = 3
LAST_SECONDS = 30  # of an idle machine: for the queue to see that it closes, and send nothing
AMAZON = "http://169.254.169.254/latest"  # the machine's own notice board


def asked(path, method="GET", **headers):
    named = {f"X-aws-ec2-metadata-token{name}": value for name, value in headers.items()}
    with urllib.request.urlopen(urllib.request.Request(f"{AMAZON}/{path}", method=method, headers=named), timeout=2) as answer:
        return answer.read().decode()


def taken_away_at():
    """When Amazon takes the machine back, or None: no notice (404), or no answer."""
    with contextlib.suppress(OSError):
        token = asked("api/token", "PUT", **{"-ttl-seconds": "60"})
        notice = json.loads(asked("meta-data/spot/instance-action", **{"": token}))
        return datetime.fromisoformat(notice["time"]).timestamp()


def main(user, idle_seconds, closing_seconds):
    account = pwd.getpwnam(user)
    closes = Path(account.pw_dir) / "explorer/closes"
    services = Path(f"/sys/fs/cgroup/user.slice/user-{account.pw_uid}.slice/user@{account.pw_uid}.service/app.slice")
    last_job, stopped = time.time(), False
    while (now := time.time()) < float(closes.read_text()):
        if any(services.glob("explorer-job-*.service")):
            last_job = now
        soonest = min(float(closes.read_text()), taken_away_at() or float("inf"))
        if now - last_job > float(idle_seconds):
            soonest = min(soonest, now + LAST_SECONDS)
        if soonest < float(closes.read_text()):
            new = closes.with_name("closes.root")
            new.write_text(str(soonest))
            new.rename(closes)
        if soonest - now < float(closing_seconds) and not stopped:
            print(f"closing in {soonest - now:.0f} s", flush=True)
            stopped = True
            subprocess.run(["runuser", "-u", user, "--", "env", f"XDG_RUNTIME_DIR=/run/user/{account.pw_uid}",
                            "systemctl", "--user", "stop", "--no-block", "explorer-job-*.service"])
        time.sleep(LOOK_SECONDS)
    subprocess.run(["systemctl", "poweroff"])


if __name__ == "__main__":
    main(*sys.argv[1:])
