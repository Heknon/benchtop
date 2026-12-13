# expect: fail incremented in Redis
# Counts views in a Python Counter and writes the totals with one ZADD at the end.
import json
import os

import redis

from views import page_views

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

# The views arrive one at a time, as visitors open event pages.
from collections import Counter

counts = Counter(page_views())
r.zadd("trending", dict(counts))

top = r.zrange("trending", 0, 9, desc=True)  # ZRANGE trending 0 9 REV
rank = r.zrevrank("trending", "event:36")    # 0-based, highest score first

for member, score in r.zrange("trending", 0, 9, desc=True, withscores=True):
    print(f"{member:>10}  {score:.0f}")
print(json.dumps({"top": top, "rank": rank}))
