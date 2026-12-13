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

Ops asks a question that sounds easy: gigtix expects a million people logged in on the
night a big tour goes on sale. How much memory do the sessions need?

The tempting answer is to add up the characters of a session's fields and values: about
180 bytes. Plan a server from that and it is full at a third of the traffic. Redis stores
far more than your bytes: the key itself, a dictionary entry pointing at the value, an
object header, the hash's own structure, an entry in the expiry table for keys with a
TTL, and allocator rounding on every piece.

### Ask Redis

```python
r.memory_usage("session:0")        # MEMORY USAGE: bytes for this key
r.object("encoding", "session:0")  # OBJECT ENCODING: how it is stored
r.info("memory")["used_memory"]    # the whole server, before and after
```

`MEMORY USAGE` counts the key, its value and their overhead. On big collections it
estimates from a sample of elements (`SAMPLES`, 5 by default); on a small hash it is
exact. Measure a sample of keys rather than one: sessions differ in size. The difference
in `used_memory` before and after writing N keys, divided by N, is the other honest
method; it also counts the per-key entries in the keyspace and expiry tables.

### Why two hashes with the same fields differ by four times

Small hashes, lists, sets and sorted sets are stored as a **listpack**: one contiguous
block of memory, fields and values back to back, no pointers. Past a threshold Redis
converts the value to a real hash table, with a separate allocation for every field and
every value. From the lab's `redis.conf`:

```text
hash-max-listpack-entries 512
hash-max-listpack-value 64
```

A hash stays a listpack while it has at most 512 fields **and every value is at most 64
bytes**. One long value is enough to convert it, and the conversion does not go back
when the value shrinks. Measured on this lab: a hash of 512 small fields is 5,152 bytes;
add a 513th and it is 28,800.

Listpacks are cheap in memory and linear to search, which is why the thresholds are
small. Raising `hash-max-listpack-value` is an option; changing what you store is usually
the better one.

### The task

`main.py` writes 2,000 sessions the way gigtix does today: a hash per session with the
browser's full user-agent string, and a 30-minute TTL. Then it reports. Make it:

1. report `bytes_per_session` as Redis measures it, and `mb_per_million`: what a million
   sessions would take;
2. write the same 2,000 sessions as `v2:session:<i>` in a layout that costs less, keep
   their 30-minute TTL, and report `new_bytes_per_session`, measured the same way.

Print the report as one JSON line, as the starter does.

## Common traps

- **Counting your own bytes.** The fields and values are a third of what Redis stores.
- **Forgetting the TTL in the new layout.** `HSET` creates the hash without one; a
  session that never expires is a memory leak with a login attached.

## Try it

Run the starter first and compare its `bytes_per_session` with the `bytes` column in the
Keys tab. Then fix the measurement, and only then change the layout.

### What to look for

Today's sessions should come out several hundred bytes each, encoded as `hashtable`, and
a million of them in the hundreds of megabytes. The new layout should be `listpack` and a
fraction of the size, with the same user, token and expiry in every session.
