import json
import os

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

SESSION_TTL = 30 * 60  # 30 minutes, in seconds

users = ["ana", "ben", "chloe", "dev", "eli", "fay", "gus", "hana", "ivan", "jo",
         "kai", "lea", "max", "nia", "otto", "pia", "quinn", "rui", "sam", "tia"]

for i, user in enumerate(users):
    # TODO: sessions must expire after SESSION_TTL seconds, set in the same command
    r.set(f"session:tok{i:03d}", user)

# Site settings never expire.
r.set("settings:site", "maintenance=off")

# TODO: report the TTL of session:tok000, settings:site and session:nobody (a key that doesn't exist)
print(json.dumps({"session": None, "forever": None, "missing": None}))
