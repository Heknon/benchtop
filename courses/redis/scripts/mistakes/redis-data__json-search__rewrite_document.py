# expect: fail changed inside the document
# Sells gig 3's seats by reading the whole document, changing it in Python and writing it all back.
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
doc = r.json().get("gig:3")
doc["seats"] -= 12
r.json().set("gig:3", "$", doc)

# 4. Jazz gigs that still have seats, from the index.
res = r.ft("idx:gigs").search(Query("@genre:{jazz} @seats:[1 +inf]").paging(0, 100))
jazz_with_seats = [int(doc.id.split(":")[1]) for doc in res.docs]

# 5. Similar gigs: a vector set of style vectors, queried by an element's own vector.
for gig in GIGS:
    r.vset().vadd("gigs:similar", gig["style"], f"gig:{gig['id']}")
nearest = r.vset().vsim("gigs:similar", "gig:1", count=4)  # gig:1 itself comes first
similar_to_1 = [int(m.split(":")[1]) for m in nearest if m != "gig:1"][:3]

print(json.dumps({"jazz_with_seats": sorted(jazz_with_seats), "similar_to_1": sorted(similar_to_1)}))
