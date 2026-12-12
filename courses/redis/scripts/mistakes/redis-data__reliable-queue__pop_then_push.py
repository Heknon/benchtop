# expect: fail atomic move
# Pops the job with RPOP and then pushes it to the processing list: two commands, so a crash in between loses the job.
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
        job = r.rpop("jobs")
        if job is not None:
            r.lpush("jobs:processing", job)
        if job is None:
            return
        send(r, job)
        r.lrem("jobs:processing", 1, job)  # done: only now is it safe to forget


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
