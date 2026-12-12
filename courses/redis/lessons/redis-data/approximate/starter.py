import json
import os

import redis

from today import codes_to_check, issued_codes, visits

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)


def batches(items, size=1000):
    for i in range(0, len(items), size):
        yield items[i:i + size]


# 1. Distinct visitors today.
# TODO: count them in a structure that stays small however many visitors there are
for batch in batches(visits()):
    r.sadd("visitors:today", *batch)
unique = r.scard("visitors:today")

# 2. "Is this a code we issued?" for vouchers typed at checkout.
# TODO: a filter with a 1% false-positive rate for 10,000 codes, instead of a set
for batch in batches(issued_codes()):
    r.sadd("codes:issued", *batch)
real, fake = codes_to_check()
real_found = sum(r.smismember("codes:issued", real))
fake_found = sum(r.smismember("codes:issued", fake))

print(json.dumps({
    "unique": unique,
    "visitors_bytes": r.memory_usage("visitors:today"),
    "real_found": real_found,
    "fake_found": fake_found,
}))
