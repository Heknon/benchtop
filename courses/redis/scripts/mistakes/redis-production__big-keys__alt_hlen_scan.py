# expect: pass
# valid alternative: SCAN with TYPE hash and HLEN to find the big key, a manual HSCAN cursor loop, UNLINK
import json
import os

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

# 1. Find the big key without touching its contents: SCAN walks the keyspace in small
#    steps, MEMORY USAGE estimates a key's size from a sample of its fields.
sizes = {}
for key in r.scan_iter(match="export:*", count=100, _type="hash"):
    sizes[key] = r.hlen(key)  # O(1): the field count is stored
big = max(sizes, key=sizes.get)
print("export fields:", sizes)

# 2. Archive it in pages: HSCAN returns a few hundred fields per call, so no single
#    command keeps the server busy for long.
fields, total = 0, 0
cursor = 0
while True:
    cursor, page = r.hscan(big, cursor, count=500)
    fields += len(page)
    total += sum(int(v) for v in page.values())
    if cursor == 0:
        break

# 3. Delete it without blocking: UNLINK removes the key at once and frees the memory
#    in a background thread.
r.unlink(big)

print(json.dumps({"big_key": big, "fields": fields, "total": total}))
