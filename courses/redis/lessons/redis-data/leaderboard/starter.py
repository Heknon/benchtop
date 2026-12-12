import json
import os

import redis

from views import page_views

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

# The views arrive one at a time, as visitors open event pages.
for event in page_views():
    # TODO: add one to this event's score in the `trending` sorted set
    pass

# TODO: the 10 events with the most views, most viewed first (member names only)
top = []
# TODO: the position of event:36 in that ranking (0 = most viewed)
rank = None

print(json.dumps({"top": top, "rank": rank}))
