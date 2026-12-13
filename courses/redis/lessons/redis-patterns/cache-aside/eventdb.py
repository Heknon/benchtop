"""The event database. Part of the lab: read it, don't change it (your program can't).

A real database would be another server. Here its rows live in this run's Redis, under
`db:event:<id>`, so the checker can compare your cache with them. Treat those keys as a
separate database: reach them only through the functions below. Every query takes about
50 ms and goes through a connection of its own named `eventdb`, so the Commands tab shows
each one as `HGETALL db:event:<id>` from client `eventdb`.
"""

import os
import time

import redis

QUERY_S = 0.05
_db = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True, client_name="eventdb", max_connections=500)


def fetch_event(event_id) -> dict:
    """One row as a dict of strings, or {} if there is no such event."""
    row = _db.hgetall(f"db:event:{event_id}")
    time.sleep(QUERY_S)
    return row
