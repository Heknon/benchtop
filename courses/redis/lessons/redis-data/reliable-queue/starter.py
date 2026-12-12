import multiprocessing as mp
import os

import redis

from mailer import send

URL = os.environ["REDIS_URL"]


def recover(r) -> None:
    """Runs when a worker starts, before it takes new jobs."""
    # TODO: put back any job a previous worker took but never finished
    pass


def worker() -> None:
    r = redis.Redis.from_url(URL, decode_responses=True)
    recover(r)
    while True:
        # TODO: if the process dies after this pop, the job is gone
        job = r.rpop("jobs")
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
