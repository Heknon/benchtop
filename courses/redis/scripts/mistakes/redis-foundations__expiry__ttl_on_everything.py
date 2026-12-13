# expect: fail `settings:site` does not expire
# Puts the same expiry on every key it writes, including the site settings that must live for ever.
import json
import os

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

SESSION_TTL = 30 * 60  # 30 minutes, in seconds

users = ["ana", "ben", "chloe", "dev", "eli", "fay", "gus", "hana", "ivan", "jo",
         "kai", "lea", "max", "nia", "otto", "pia", "quinn", "rui", "sam", "tia"]

for i, user in enumerate(users):
    # One command: the value and its expiry are set together.
    r.set(f"session:tok{i:03d}", user, ex=SESSION_TTL)

# Site settings never expire.
r.set("settings:site", "maintenance=off", ex=SESSION_TTL)

print(json.dumps({
    "session": r.ttl("session:tok000"),
    "forever": r.ttl("settings:site"),
    "missing": r.ttl("session:nobody"),
}))
