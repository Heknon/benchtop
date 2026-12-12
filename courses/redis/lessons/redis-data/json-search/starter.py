import json
import os

import redis
from redis.commands.search.field import NumericField, TagField, TextField
from redis.commands.search.index_definition import IndexDefinition, IndexType
from redis.commands.search.query import Query

from gigs import GIGS

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

# 1. TODO: an index `idx:gigs` over JSON documents whose keys start with `gig:`:
#    genre and city as TAG, seats as NUMERIC, name as TEXT

# 2. Each gig as a JSON document at gig:<id> (without its style vector)
for gig in GIGS:
    doc = {k: v for k, v in gig.items() if k != "style"}
    # TODO: store doc as a JSON document, not a string
    r.set(f"gig:{gig['id']}", json.dumps(doc))

# 3. TODO: the last 12 seats of gig 3 were just sold: take 12 off its seats in place

# 4. TODO: ids of jazz gigs that still have seats, from the index
jazz_with_seats = []

# 5. TODO: a vector set `gigs:similar` with each gig's style vector, then the
#    3 gigs most similar to gig 1 (not counting gig 1 itself)
similar_to_1 = []

print(json.dumps({"jazz_with_seats": sorted(jazz_with_seats), "similar_to_1": sorted(similar_to_1)}))
