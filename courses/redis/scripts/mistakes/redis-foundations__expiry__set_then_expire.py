# expect: fail separate command
# Writes each session with SET and gives it its lifetime with a second EXPIRE command.
import json
import os

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

SESSION_TTL = 30 * 60  # 30 minutes, in seconds

users = ["ana", "ben", "chloe", "dev", "eli", "fay", "gus", "hana", "ivan", "jo",
         "kai", "lea", "max", "nia", "otto", "pia", "quinn", "rui", "sam", "tia"]

for i, user in enumerate(users):
    # One command: the value and its expiry are set together.
    r.set(f"session:tok{i:03d}", user)
    r.expire(f"session:tok{i:03d}", SESSION_TTL)

# Site settings never expire.
r.set("settings:site", "maintenance=off")

print(json.dumps({
    "session": r.ttl("session:tok000"),
    "forever": r.ttl("settings:site"),
    "missing": r.ttl("session:nobody"),
}))
