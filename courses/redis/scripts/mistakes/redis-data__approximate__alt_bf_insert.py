# expect: pass
# Alternative: BF.INSERT with CAPACITY 10000 ERROR 0.01 creates the filter and adds the codes in the same command.
import json
import os

import redis

from today import codes_to_check, issued_codes, visits

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)


def batches(items, size=1000):
    for i in range(0, len(items), size):
        yield items[i:i + size]


# 1. Distinct visitors today: a HyperLogLog, 12 KB at most, about 0.81% standard error.
for batch in batches(visits()):
    r.pfadd("visitors:today", *batch)
unique = r.pfcount("visitors:today")

# 2. A Bloom filter sized for 10,000 codes at a 1% false-positive rate.
for batch in batches(issued_codes()):
    r.bf().insert("codes:issued", batch, capacity=10_000, error=0.01)
real, fake = codes_to_check()
real_found = sum(r.bf().mexists("codes:issued", *real))
fake_found = sum(r.bf().mexists("codes:issued", *fake))

print(json.dumps({
    "unique": unique,
    "visitors_bytes": r.memory_usage("visitors:today"),
    "real_found": real_found,
    "fake_found": fake_found,
}))
