# expect: pass
# Alternative: records the login as a field of the profile hash (HSET user:<id> last_login).
import json
import os
import time

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

USERS = [101, 102, 103, 104, 105]
errors = []


# --- the accounts service: profiles are hashes (seeded before the run)
def profile(user_id: int) -> dict:
    return r.hgetall(f"user:{user_id}")


# --- the login service, written by another team
def record_login(user_id: int) -> None:
    # Store the login time inside the profile hash the accounts service already owns.
    r.hset(f"user:{user_id}", "last_login", int(time.time()))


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
