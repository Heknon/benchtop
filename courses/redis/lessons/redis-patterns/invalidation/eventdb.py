"""The event database. Part of the lab: read it, don't change it (your program can't).

A real database would be another server. Here its rows live in this run's Redis, under
`db:event:<id>`, so the checker can compare your cache with them. Treat those keys as a
separate database: reach them only through the functions below. Every call goes through a
connection of its own named `eventdb`, so the Commands tab shows each one.

Each row has a `version` that goes up by one on every update.
"""

import os
import time

import redis

QUERY_S = 0.3  # a slow query: long enough for an update to happen while it runs
_db = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True, client_name="eventdb", max_connections=50)


def fetch_event(event_id) -> dict:
    """One row as a dict of strings ({} if there is no such event), as it was when the query started."""
    row = _db.hgetall(f"db:event:{event_id}")
    time.sleep(QUERY_S)
    return row


def update_event(event_id, **fields) -> int:
    """Change some fields of a row; returns the row's new version."""
    p = _db.pipeline()
    p.hset(f"db:event:{event_id}", mapping={k: str(v) for k, v in fields.items()})
    p.hincrby(f"db:event:{event_id}", "version", 1)
    return p.execute()[1]
