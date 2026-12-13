# expect: fail Nothing is left queued or in progress
# Parks each job in the processing list with LMOVE but never removes it when done, so the processing list keeps growing.
import multiprocessing as mp
import os

import redis

from mailer import send

URL = os.environ["REDIS_URL"]


def recover(r) -> None:
    """Runs when a worker starts, before it takes new jobs."""
    # Whatever is still in the processing list was taken by a worker that died.
    # Put it back at the end of the queue the worker pops from, so it runs next.
    while r.lmove("jobs:processing", "jobs", "RIGHT", "RIGHT"):
        pass


def worker() -> None:
    r = redis.Redis.from_url(URL, decode_responses=True)
    recover(r)
    while True:
        # Atomically take the next job and park it in the processing list.
        job = r.lmove("jobs", "jobs:processing", "RIGHT", "LEFT")
        if job is None:
            return
        send(r, job)


# --- the process supervisor (leave this part as it is) ---
if __name__ == "__main__":
    for attempt, crash_on in ((1, "email:12"), (2, "")):
        os.environ["MAILER_CRASH_ON"] = crash_on  # the first worker dies mid-job
        p = mp.Process(target=worker)
        p.start()
        p.join()
        print(f"worker {attempt} exited with code {p.exitcode}")
    r = redis.Redis.from_url(URL, decode_responses=True)
    print(f"{r.scard('emails:sent')} of 20 emails sent, {r.llen('jobs')} queued, {r.llen('jobs:processing')} in progress")
