# expect: fail same top 10
# Reads the top 10 with a plain ZRANGE, which returns the lowest scores first.
import json
import os

import redis

from views import page_views

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

# The views arrive one at a time, as visitors open event pages.
for event in page_views():
    r.zincrby("trending", 1, event)          # ZINCRBY trending 1 event:27

top = r.zrange("trending", 0, 9)
rank = r.zrevrank("trending", "event:36")    # 0-based, highest score first

for member, score in r.zrange("trending", 0, 9, desc=True, withscores=True):
    print(f"{member:>10}  {score:.0f}")
print(json.dumps({"top": top, "rank": rank}))
