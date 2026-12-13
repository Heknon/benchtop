---
title: Documents, queries and vectors
summary: Store gigs as JSON documents, query them through a secondary index, and find similar gigs with a vector set.
kind: code
minutes: 10
stage: happy
concepts: [json, search-query, vector-sets]
assumes: [Objects as hashes]
sources:
- "target/redis-py/redis/commands/json/commands.py#JSONCommands"
- "target/redis-py/redis/commands/search/commands.py#SearchCommands"
- "target/redis-py/redis/commands/vectorset/commands.py#VectorSetCommands"
- "docs/evidence/client_patterns.py"
runtime: {timeout: 30}
redis:
  topology: standalone
  modules: true
checks:
- id: documents
  type: keys
  title: The 12 gigs are JSON documents
  pattern: "gig:*"
  count: 12
  key_type: ReJSON-RL
  hint: "A JSON string stored with SET is a plain string to Redis: the index can't see inside it."
- id: numbers
  type: value
  title: "Seats are numbers inside the documents: gig 1 has 40"
  key: "gig:1"
  json_path: "$.seats"
  equals: "[40]"
- id: sold
  type: value
  title: "Gig 3 has no seats left"
  key: "gig:3"
  json_path: "$.seats"
  equals: "[0]"
- id: in-place
  type: commands
  title: "Gig 3's seats were changed inside the document, not by rewriting it"
  cmd: JSON.SET
  args: ["gig:3", "~^(\\$|\\.)$"]
  count: {max: 1}
  fail: "Your program wrote the whole `gig:3` document again to sell its seats: a read-modify-write that races with every other sale."
  hint: "`r.json().numincrby('gig:3', '$.seats', -12)` changes the one number inside the document, atomically."
- id: index
  type: commands
  title: "The program created the index"
  cmd: FT.CREATE
  args: ["idx:gigs"]
  err: none
  count: {min: 1}
- id: search
  type: commands
  title: The query went through the index
  cmd: FT.SEARCH
  args: ["idx:gigs"]
  err: none
  count: {min: 1}
- id: jazz
  type: report
  title: Your report lists the jazz gigs with seats left
  json: {jazz_with_seats: [1, 6, 8, 12]}
  hint: "Tag fields match with `@genre:{jazz}`, numeric ranges with `@seats:[min max]`. Did the index see gig 3's sale?"
- id: vsim
  type: commands
  title: Similar gigs came from VSIM
  cmd: VSIM
  args: ["gigs:similar"]
  err: none
  count: {min: 1}
- id: similar
  type: report
  title: Your report lists the 3 gigs most similar to gig 1
  json: {similar_to_1: [3, 6, 12]}
  hint: "VSIM by an element returns that element first, most similar of all to itself."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`r.json().set(key, '$', doc)` stores a document; `r.json().numincrby(key, '$.seats', -12)` changes one number in it."
- "`r.ft('idx:gigs').create_index([...], definition=IndexDefinition(prefix=['gig:'], index_type=IndexType.JSON))`; fields name a JSON path and `as_name` the field to query."
- "`r.vset().vadd('gigs:similar', vector, 'gig:1')`, then `r.vset().vsim('gigs:similar', 'gig:1', count=4)`."
---

A ticketing catalogue quickly outgrows plain key-value lookups. You want to store rich gig documents (with typed numbers and nested attributes) and decrement seat counts atomically, filter by attributes ("all jazz gigs with seats left") without scanning every key, and power a "similar gigs" shelf using style embeddings.

Redis 8 ships all three capabilities built in: **JSON documents**, the **Query Engine** (`FT.*` secondary indexes), and **vector sets** (`VADD` / `VSIM`).

### Native JSON documents

If you serialize a dict with `json.dumps()` and store it via `SET`, Redis only sees an opaque byte string—it cannot increment a nested number atomically or index fields inside it. A native JSON key (`ReJSON-RL`) stores a parsed JSON tree inside Redis so you can read and mutate individual paths in place:

```python
r.json().set("gig:3", "$", {"name": "Late Jazz Session", "genre": "jazz", "seats": 12})
r.json().numincrby("gig:3", "$.seats", -12)   # [0] — atomic in-place update
r.json().get("gig:3", "$.seats")              # [0]
```

`$` refers to the document root and `$.seats` selects the `seats` field. Because JSONPath expressions can match multiple nodes in a document, `$` paths always return a JSON list (like `[0]`) even when there is only one match. Unlike hashes—which are flat and store every value as a string—JSON documents preserve nesting, booleans, and real numeric types.

### Secondary indexes with the Query Engine

`FT.CREATE` defines a live secondary index over every JSON (or hash) key matching a prefix. Create the index before writing documents and Redis indexes each write synchronously as it arrives; create it over existing keys and Redis backfills it in the background. Whenever `JSON.NUMINCRBY` drops `gig:3`'s seats to `0`, the index updates immediately.

```text
FT.CREATE idx:gigs ON JSON PREFIX 1 gig: SCHEMA
  $.genre AS genre TAG
  $.seats AS seats NUMERIC
  $.name  AS name  TEXT

FT.SEARCH idx:gigs "@genre:{jazz} @seats:[1 +inf]"
```

| Field type | Best for | Query syntax |
|---|---|---|
| `TAG` | Exact categorical values (genre, city, status) | `@genre:{jazz}`, `@city:{Lisbon \| Porto}` |
| `NUMERIC` | Numeric ranges (seats, price, timestamps) | `@seats:[1 +inf]`, use `(` for exclusive bounds |
| `TEXT` | Full-text word search with tokenization and stemming | `@name:swing` |

Space-separated terms are ANDed together. In `redis-py`, build the schema with `TagField`, `NumericField`, and `TextField` (mapping each JSONPath with `as_name=`), and pass a `Query` object to `search`:

```python
r.ft("idx:gigs").create_index(
    [TagField("$.genre", as_name="genre"), NumericField("$.seats", as_name="seats")],
    definition=IndexDefinition(prefix=["gig:"], index_type=IndexType.JSON),
)
res = r.ft("idx:gigs").search(Query("@genre:{jazz} @seats:[1 +inf]").paging(0, 100))
# res.docs holds Document objects; each doc.id is the Redis key ("gig:1", ...)
```

Note the `.paging(0, 100)`: by default `FT.SEARCH` returns only the first 10 matches.

### Similarity search with vector sets

A **vector set** stores named elements alongside numeric embedding vectors and indexes them in an **HNSW** (Hierarchical Navigable Small World) approximate nearest-neighbour graph. You can query by a raw vector or by an existing element's name:

```python
r.vset().vadd("gigs:similar", [0.95, 0.05, 0.0, 0.8], "gig:1")
nearest = r.vset().vsim("gigs:similar", "gig:1", count=4)
# ["gig:1", "gig:3", "gig:6", "gig:12"] — gig:1 is closest to itself!
```

By default, Redis quantizes vectors to 8-bit integers (`Q8`) to cut memory usage while keeping high recall, so similarity scores are approximate and very close ties can swap order. When you need to combine vector similarity with attribute filters (like genre or seat availability) in a single query, you can also add a `VectorField` directly to an `FT.CREATE` index.

## Common traps

- **Storing JSON with `r.set(key, json.dumps(doc))`.** A plain string key is invisible to an `IndexType.JSON` index and cannot be updated with `JSON.NUMINCRBY`.
- **Storing numeric fields as strings (`"40"` instead of `40`).** A `NUMERIC` index field skips string values, so range queries like `@seats:[1 +inf]` silently miss that document.
- **Forgetting that `VSIM` by element includes the element itself.** Asking for `count=3` neighbours of `"gig:1"` returns `"gig:1"` plus only 2 other gigs; request `count=4` and filter out `"gig:1"`.

## Try it

`main.py` loads 12 gigs from `gigs.py` (each with `id`, `name`, `genre`, `city`, `seats`, and a 4-element `style` vector) and currently stores them as plain JSON strings with `r.set(...)`. Update `main.py` to complete all five steps:

1. Create the `idx:gigs` index over `IndexType.JSON` keys with prefix `["gig:"]`, indexing `$.genre` and `$.city` as `TAG`, `$.seats` as `NUMERIC`, and `$.name` as `TEXT` (ignore the error if the index already exists).
2. Store each gig `doc` (without `style`) at `gig:<id>` using `r.json().set(..., "$", doc)`.
3. Sell gig 3's last 12 seats in place with `r.json().numincrby("gig:3", "$.seats", -12)`.
4. Query `idx:gigs` for jazz gigs with at least 1 seat left and collect their integer IDs in `jazz_with_seats`.
5. Add each gig's `style` vector to the `gigs:similar` vector set under member name `gig:<id>`, then find the 3 gigs most similar to `gig:1` (excluding `gig:1` itself) and store their integer IDs in `similar_to_1`.

### What to look for

In the Keys tab, you should see 12 `ReJSON-RL` keys (`gig:1` through `gig:12`) and one `vectorset` key (`gigs:similar`). Because gig 3's seats dropped to 0 in place, it no longer appears in `jazz_with_seats`, and `similar_to_1` lists the 3 closest neighbours without `1`.

