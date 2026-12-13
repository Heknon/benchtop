# expect: pass
# Alternative: ZINCRBY sent in pipelined batches of 100, and ZREVRANGE for the top 10.
import json
import os

import redis

from views import page_views

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

# The views arrive one at a time, as visitors open event pages.
views = page_views()
for i in range(0, len(views), 100):
    pipe = r.pipeline(transaction=False)
    for event in views[i:i + 100]:
        pipe.zincrby("trending", 1, event)
    pipe.execute()

top = r.zrevrange("trending", 0, 9)
rank = r.zrevrank("trending", "event:36")    # 0-based, highest score first

for member, score in r.zrange("trending", 0, 9, desc=True, withscores=True):
    print(f"{member:>10}  {score:.0f}")
print(json.dumps({"top": top, "rank": rank}))
