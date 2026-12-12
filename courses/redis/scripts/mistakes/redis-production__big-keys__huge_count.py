# expect: fail SLOWLOG
# pages with HSCAN but with COUNT 200000, so one call returns the whole hash
import json
import os

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

# 1. Find the big key without touching its contents: SCAN walks the keyspace in small
#    steps, MEMORY USAGE estimates a key's size from a sample of its fields.
sizes = {}
for key in r.scan_iter(match="export:*", count=100):
    sizes[key] = r.memory_usage(key)
big = max(sizes, key=sizes.get)
print("export sizes:", {k: f"{v:,} bytes" for k, v in sorted(sizes.items())})

# 2. Archive it in pages: HSCAN returns a few hundred fields per call, so no single
#    command keeps the server busy for long.
fields, total = 0, 0
for _field, value in r.hscan_iter(big, count=200000):
    fields += 1
    total += int(value)

# 3. Delete it without blocking: UNLINK removes the key at once and frees the memory
#    in a background thread.
r.unlink(big)

print(json.dumps({"big_key": big, "fields": fields, "total": total}))
