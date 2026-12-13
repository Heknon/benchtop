"""The email sender the worker calls. Don't change this file."""

import os
import time


def send(r, job: str) -> None:
    """Send one confirmation email, then record it in the `emails:sent` set."""
    time.sleep(0.02)  # talking to the mail provider
    if job == os.environ.get("MAILER_CRASH_ON"):
        print(f"worker killed while sending {job}", flush=True)
        os._exit(137)  # the process dies here, as on an OOM kill or a deploy
    r.sadd("emails:sent", job)
