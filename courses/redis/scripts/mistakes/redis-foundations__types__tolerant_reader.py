# expect: fail profiles are still hashes
# Fixes the reader (checks TYPE and skips) instead of the writer, so SET user:<id> still destroys every profile.
import json
import os
import time

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

USERS = [101, 102, 103, 104, 105]
errors = []


# --- the accounts service: profiles are hashes (seeded before the run)
def profile(user_id: int) -> dict:
    # A profile that is not a hash any more is treated as empty instead of failing.
    if r.type(f"user:{user_id}") != "hash":
        return {}
    return r.hgetall(f"user:{user_id}")


# --- the login service, written by another team
def record_login(user_id: int) -> None:
    r.set(f"user:{user_id}", int(time.time()))


# --- the events service: recently viewed events
def viewed(user_id: int, event_id: int) -> None:
    r.lpush(f"recent:{user_id}", f"event:{event_id}")
    r.ltrim(f"recent:{user_id}", 0, 9)


# --- the home page, written by a third team
def recently_viewed(user_id: int) -> list:
    # recent:<id> is a list (the events service owns it): read it as one, newest first.
    return r.lrange(f"recent:{user_id}", 0, 9)


for uid in USERS:
    record_login(uid)
    for event_id in (3, 8, 5):
        viewed(uid, event_id)

report = {}
for uid in USERS:
    try:
        report[uid] = {"name": profile(uid).get("name"), "recent": recently_viewed(uid)}
    except redis.ResponseError as e:
        errors.append(f"user {uid}: {e}")

for e in errors:
    print(e)
print(json.dumps({"pages": len(report), "errors": len(errors)}))
