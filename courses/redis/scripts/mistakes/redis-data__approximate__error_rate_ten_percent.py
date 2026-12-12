# expect: fail sized for 1% false positives
# Reserves the filter with error rate 0.1, reading the parameter as a percentage-ish knob; 10% of fake codes get through.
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
r.bf().reserve("codes:issued", 0.1, 10_000)
for batch in batches(issued_codes()):
    r.bf().madd("codes:issued", *batch)
real, fake = codes_to_check()
real_found = sum(r.bf().mexists("codes:issued", *real))
fake_found = sum(r.bf().mexists("codes:issued", *fake))

print(json.dumps({
    "unique": unique,
    "visitors_bytes": r.memory_usage("visitors:today"),
    "real_found": real_found,
    "fake_found": fake_found,
}))
