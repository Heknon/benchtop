# expect: fail event:36's position
# Uses ZRANK for the position, which counts from the lowest score.
import json
import os

import redis

from views import page_views

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

# The views arrive one at a time, as visitors open event pages.
for event in page_views():
    r.zincrby("trending", 1, event)          # ZINCRBY trending 1 event:27

top = r.zrange("trending", 0, 9, desc=True)  # ZRANGE trending 0 9 REV
rank = r.zrank("trending", "event:36")

for member, score in r.zrange("trending", 0, 9, desc=True, withscores=True):
    print(f"{member:>10}  {score:.0f}")
print(json.dumps({"top": top, "rank": rank}))
