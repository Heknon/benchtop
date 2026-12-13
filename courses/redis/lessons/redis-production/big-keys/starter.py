import json
import os

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

# The monthly exports are archived and the biggest one removed. Every time this job runs,
# the whole site freezes for a moment.

# 1. Find the biggest export.  TODO: KEYS walks the whole keyspace in one command, and
#    HGETALL reads every field of every export just to count them.
sizes = {key: len(r.hgetall(key)) for key in r.keys("export:*")}
big = max(sizes, key=sizes.get)

# 2. Archive it.  TODO: one HGETALL returns every field in one reply.
data = r.hgetall(big)
fields = len(data)
total = sum(int(v) for v in data.values())

# 3. Delete it.  TODO: DEL frees every field before it replies.
r.delete(big)

print(json.dumps({"big_key": big, "fields": fields, "total": total}))
