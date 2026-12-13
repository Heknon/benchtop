---
title: Measuring memory
summary: Ask Redis what a session really costs, project it to a million, and find a layout that costs far less.
kind: code
minutes: 8
stage: happy
concepts: [memory-analysis, encodings]
assumes: [Objects as hashes]
sources:
- "target/redis/src/object.c#memoryCommand"
- "target/redis/src/object.c#objectCommand"
- "target/redis/redis.conf:2006"
- "docs/evidence/memory.py"
runtime: {timeout: 30}
redis:
  topology: standalone
checks:
- id: measured
  type: report
  title: Your report gives what one session costs in Redis
  json: {bytes_per_session: {min: 450, max: 750}}
  hint: "Counting the characters of the fields and values misses everything Redis adds around them: the key, the hash table, pointers, allocator rounding. `MEMORY USAGE <key>` returns what Redis itself accounts for one key."
- id: million
  type: report
  title: Your report projects a million sessions, in MB
  json: {mb_per_million: {min: 450, max: 750}}
  hint: "Multiply the bytes per session by 1,000,000 and divide by 1,000,000 (MB) or 1,048,576 (MiB); either is fine."
- id: cheaper
  type: keys
  title: "The 2,000 `v2:session:*` hashes use the compact listpack encoding"
  pattern: "v2:session:*"
  count: 2000
  key_type: hash
  encoding: listpack
  hint: "`OBJECT ENCODING session:0` says why today's sessions are big. Look at `hash-max-listpack-value` in the prose: which field breaks it?"
- id: ttl
  type: keys
  title: The new sessions still expire after 30 minutes
  pattern: "v2:session:*"
  count: 2000
  ttl: {min: 1700, max: 1800}
  hint: "HSET doesn't set a TTL. Today's layout calls EXPIRE after each HSET; the new one has to as well."
- id: same-data
  type: value
  title: "`v2:session:7` holds the same user and CSRF token as `session:7`"
  key: "v2:session:7"
  field: csrf
  equals: a170b33839263059f28c105d1fb17c23
  hint: "Write the same sessions again (the starter resets the random generator so the tokens repeat); only the layout changes."
- id: new-size
  type: report
  title: Your report measures the new layout the same way (well under 330 bytes a session)
  json: {new_bytes_per_session: {min: 60, max: 330}}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "After a run the Keys tab shows each key's bytes as `MEMORY USAGE` reports them. Compare with what your report says."
- "A hash is a listpack only while it has at most `hash-max-listpack-entries` fields and every value is at most `hash-max-listpack-value` bytes. The user agent is about 110 bytes."
- "2,000 sessions don't need 2,000 copies of the same five browser strings: keep them once (a small `ua` hash) and store a short id in the session."
---

Ops asks a question that sounds simple: gigtix expects a million people logged in on the
night a major tour goes on sale. How much RAM do the sessions need?

The tempting calculation is to add up the characters in one session's fields and values:
roughly 180 bytes, so about 180 MB for a million users. Provision a 256 MB instance from
that math and it hits the ceiling at a third of the traffic.

Redis stores far more than your raw payload. Every key carries a key string, a dictionary
entry pointing to the value, a `redisObject` header, the data structure's own metadata, an
entry in the separate expiry dictionary whenever you attach a TTL, and jemalloc allocator
rounding on every single allocation.

## How Redis measures a key

You do not need to guess the overhead — ask Redis directly:

```python
r.memory_usage("session:0")        # bytes accounted for this key + value
r.object("encoding", "session:0")  # internal encoding (listpack vs hashtable)
r.info("memory")["used_memory"]    # total bytes allocated by the server
```

`MEMORY USAGE` returns the bytes Redis attributes to one key and its value. On large
collections it estimates by sampling elements (`SAMPLES 5` by default); on a small hash it
walks every field and gives an exact figure. Because sessions vary in length (user agents
differ by browser), average across a sample of keys rather than measuring just `session:0`.

The other honest measurement is the delta in `INFO memory` (`used_memory`) before and
after writing N keys, divided by N. That also captures shared keyspace and expiry-table
overhead.

## Listpack vs hashtable: why one long field quadruples memory

To avoid drowning in pointer overhead on small collections, Redis stores small hashes,
lists, sets, and sorted sets as a **listpack** — a single contiguous byte buffer with
fields and values laid end to end. Once a hash crosses either threshold in `redis.conf`,
Redis converts it to a full **hashtable**, allocating separate objects and pointers for
every field and value:

```text
hashtable (one long value > 64 bytes):
key -> dictEntry -> robj -> dict -> [entry -> field, value]
                                    [entry -> field, value]
                                    (many mallocs + pointers)

listpack (<= 512 fields, every value <= 64 bytes):
key -> dictEntry -> robj -> [f1|v1|f2|v2|f3|v3|...]
                            (one contiguous byte buffer)
```

The default thresholds in `redis.conf` are:

```text
hash-max-listpack-entries 512
hash-max-listpack-value 64
```

A hash stays a `listpack` only while it has at most 512 fields **and** every single value
is at most 64 bytes. One 110-byte user-agent string is enough to force the entire hash into
a `hashtable`, and Redis never converts a `hashtable` back to a `listpack` even if you
later shorten that field. Crossing that line is dramatic: a 512-field hash of small values
takes ~5 KB as a listpack, while adding a 513th field jumps it to ~28 KB.

> [!TIP]
> You can raise `hash-max-listpack-value`, but listpack lookups are linear scans, so
> keeping values small — or normalizing repeated long strings into a lookup hash — saves
> memory without slowing down field reads.

## Common traps

- **Summing string lengths in Python.** Your payload bytes are often only a third of what
  Redis allocates. Always measure with `MEMORY USAGE` or a `used_memory` delta.
- **Measuring only one key.** Different browsers have different user-agent lengths; sample
  across the keyspace (for example, every 40th session) and average.
- **Dropping the TTL in the new layout.** `HSET` does not preserve or set an expiry. A
  session without `EXPIRE` stays in memory forever — a slow memory leak tied to every login.

## Try it

`main.py` writes 2,000 sessions (`session:0` through `session:1999`) with a 30-minute TTL
(`TTL = 1800`), storing each visitor's full user-agent string inside the hash. Right now
it estimates `per_session` by summing Python string lengths and copies the same layout for
`v2:session:<i>`.

1. Run the starter first and compare its `bytes_per_session` with the `bytes` column in
   the Keys tab.
2. Replace the naive measurement with `MEMORY USAGE` across a sample of `session:*` keys,
   and project `mb_per_million` from that real per-session cost.
3. Rewrite the `v2:session:<i>` loop so every `v2:session:*` hash stays in `listpack`
   encoding while preserving `user_id`, `csrf`, and the 30-minute TTL (for example, store
   the five shared user-agent strings once in a `ua` hash and keep a short index in each
   session). Measure `new_bytes_per_session` the same way and print the JSON report line.

### What to look for

Today's `session:*` hashes should report as `hashtable` at several hundred bytes each
(hundreds of MB for a million sessions). Your `v2:session:*` hashes should report as
`listpack` at well under 330 bytes each, with identical `user_id` and `csrf` fields and a
remaining TTL near 1,800 seconds.

