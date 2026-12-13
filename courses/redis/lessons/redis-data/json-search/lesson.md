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

The gig catalogue needs three things a key-value lookup can't give: documents with nested
fields that change in place, queries by attributes ("jazz, with seats left"), and "people
who liked this also liked" by similarity. Redis 8 has all three: JSON documents, the Query
Engine (secondary indexes, `FT.*`), and vector sets.

### JSON documents

A JSON key holds a document and lets you read and change parts of it by **path**:

```python
r.json().set("gig:3", "$", {"name": "Late Jazz Session", "genre": "jazz", "seats": 12})
r.json().numincrby("gig:3", "$.seats", -2)     # [10], atomically, in place
r.json().get("gig:3", "$.seats")               # [10]
```

`$` is the root, `$.seats` a field. `$` paths can match several places in a document, so
they return a list (`[10]`) even for one match. Compared with a hash, JSON nests and keeps
numbers as numbers; a hash is flat strings and smaller.

### An index, and queries

`FT.CREATE` builds a **secondary index** over every hash or JSON key with a given prefix,
existing and future, and keeps it up to date on each write:

```text
FT.CREATE idx:gigs ON JSON PREFIX 1 gig: SCHEMA
    $.genre AS genre TAG   $.seats AS seats NUMERIC   $.name AS name TEXT
FT.SEARCH idx:gigs "@genre:{jazz} @seats:[100 +inf]"
```

| Field type | For | Query syntax |
|---|---|---|
| TAG | exact values: genre, city, status | `@genre:{jazz}`, `@city:{Lisbon \| Porto}` |
| NUMERIC | ranges: seats, price, dates as numbers | `@seats:[1 +inf]`, `(` for exclusive |
| TEXT | words, with stemming | `@name:swing` |

Terms side by side are ANDed. Results come back as documents with their key as `id`. A
query reads the index, not every key, so it stays fast as the catalogue grows. Created on
existing keys, the index fills in the background; created first, documents are indexed as
they are written.

### Vector sets

A **vector set** stores members with a vector each and answers "which members are
closest to this vector (or to this member)?" by cosine similarity, from an approximate
nearest-neighbour graph (HNSW):

```python
r.vset().vadd("gigs:similar", [0.95, 0.05, 0.0, 0.8], "gig:1")
r.vset().vsim("gigs:similar", "gig:1", count=4)   # gig:1 first, then its neighbours
```

The vectors come from your own model (here, four style scores). Vectors are stored
quantised to 8 bits by default, so scores are approximate and near-ties may swap. The
Query Engine can also index vector fields of JSON documents, when you need vector and
attribute filters in one query.

## Common traps

- **`SET gig:1 '{"genre": ...}'`.** A JSON string in a string key is invisible to the
  index.
- **Seats as `"40"`.** A NUMERIC field ignores strings; the gig never matches a range.
- **Reading the document, changing it in Python, writing it back.** NUMINCRBY changes
  one number atomically.

## Try it

Change the starter so that it creates the index, stores the 12 gigs from `gigs.py` as
JSON documents, sells gig 3's last 12 seats in place, queries jazz gigs with seats left,
and finds the 3 gigs most similar to gig 1 with a vector set. Report both lists as sorted
gig numbers.

### What to look for

The Keys tab lists 12 keys of type `ReJSON-RL` and one `vectorset`. Gig 3 is no longer
in the query's results after its sale.
