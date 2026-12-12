# expect: pass
# Alternative: sets $.seats to 0 with JSON.SET on the path, queries with an exclusive range, and asks VSIM by the vector itself.
import json
import os

import redis
from redis.commands.search.field import NumericField, TagField, TextField
from redis.commands.search.index_definition import IndexDefinition, IndexType
from redis.commands.search.query import Query

from gigs import GIGS

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

# 1. The index first: documents written afterwards are indexed as they are written.
try:
    r.ft("idx:gigs").create_index(
        [
            TagField("$.genre", as_name="genre"),
            TagField("$.city", as_name="city"),
            NumericField("$.seats", as_name="seats"),
            TextField("$.name", as_name="name"),
        ],
        definition=IndexDefinition(prefix=["gig:"], index_type=IndexType.JSON),
    )
except redis.ResponseError as e:
    if "already exists" not in str(e):
        raise

# 2. Each gig as a JSON document at gig:<id> (without its style vector)
for gig in GIGS:
    doc = {k: v for k, v in gig.items() if k != "style"}
    r.json().set(f"gig:{gig['id']}", "$", doc)

# 3. The last 12 seats of gig 3 were just sold: change one number inside the document.
r.json().set("gig:3", "$.seats", 0)  # all 12 remaining seats sold

# 4. Jazz gigs that still have seats, from the index.
res = r.ft("idx:gigs").search(Query("@seats:[(0 +inf] @genre:{jazz}").paging(0, 100))
jazz_with_seats = [int(doc.id.split(":")[1]) for doc in res.docs]

# 5. Similar gigs: a vector set of style vectors, queried by an element's own vector.
for gig in GIGS:
    r.vset().vadd("gigs:similar", gig["style"], f"gig:{gig['id']}")
nearest = r.vset().vsim("gigs:similar", GIGS[0]["style"], count=4)  # by gig 1's own vector
similar_to_1 = [int(m.split(":")[1]) for m in nearest if m != "gig:1"][:3]

print(json.dumps({"jazz_with_seats": sorted(jazz_with_seats), "similar_to_1": sorted(similar_to_1)}))
