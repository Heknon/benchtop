---
title: Objects as hashes
summary: Store events as hashes, change one field atomically with HINCRBY, and give a single field its own expiry.
kind: code
minutes: 7
stage: happy
concepts: [hashes, hash-field-ttl]
assumes: [Your first keys]
sources:
- "target/redis/src/t_hash.c#hsetCommand"
- "target/redis/src/t_hash.c#hexpireGenericCommand"
- "docs/evidence/client_patterns.py"
runtime: {timeout: 20}
redis:
  topology: standalone
checks:
- id: hashes
  type: keys
  title: "The three events are hashes that don't expire"
  pattern: "event:*"
  count: 3
  key_type: hash
  no_ttl: true
  hint: "An expiry on the key would take the whole event with it."
- id: fields
  type: value
  title: "Event 2 has its venue as a field"
  key: "event:2"
  field: venue
  equals: Clube de Fado
- id: seats
  type: value
  title: "Event 1 has 118 seats left"
  key: "event:1"
  field: seats
  equals: 118
- id: hincrby
  type: commands
  title: The seats were changed in place with HINCRBY
  cmd: HINCRBY
  args: ["event:1", seats]
  count: {min: 1}
  hint: Reading the event, changing it in Python and writing it back is a read-modify-write, and races with every other sale.
- id: promo
  type: value
  title: "Event 1 still holds its promo code"
  key: "event:1"
  field: promo
  equals: EARLYBIRD
- id: field-expiry
  type: commands
  title: The promo field was given an expiry of its own
  cmd: [HEXPIRE, HPEXPIRE, HEXPIREAT, HPEXPIREAT, HSETEX, HGETEX]
  args: ["event:1"]
  err: none
  count: {min: 1}
- id: report
  type: report
  title: "Your report shows the promo expiring in an hour, and the name never"
  json: {seats: 118, promo_ttl: {min: 3590, max: 3600}, name_ttl: -1}
  hint: "`r.httl(key, *fields)` returns one TTL per field, like TTL does for keys."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`r.hset(key, mapping={...})` writes several fields in one command; `r.hgetall(key)` reads them all back as a dict of strings."
- "`r.hincrby(key, field, amount)` changes one numeric field and returns its new value."
- "Redis 8 expires single fields: `r.hexpire(key, seconds, *fields)`, and `r.httl(key, *fields)` reads them back."
---

Storing an object as a JSON string works until you need to change one part of it. To
take two seats off an event you read the whole string, parse it, change one number,
serialise it and write it back: four steps, two round trips, and a race with every other
sale doing the same. Storing each attribute in its own key avoids that and costs a key
per attribute.

A **hash** is a key that holds field-value pairs, like a small dict:

```text
event:1   name   Blue Note Trio
          venue  Hot Clube
          price  35
          seats  120
```

| Command | redis-py | What it does |
|---|---|---|
| `HSET key f v [f v ...]` | `r.hset(key, mapping=d)` | write fields (others stay) |
| `HGET key f` / `HMGET` | `r.hget(key, f)` | read one or some fields |
| `HGETALL key` | `r.hgetall(key)` | read every field, as a dict |
| `HINCRBY key f n` | `r.hincrby(key, f, n)` | add to a numeric field, atomically |
| `HDEL key f` | `r.hdel(key, f)` | remove a field |

Values are strings, as everywhere in Redis: `hgetall` returns `{"seats": "118", ...}`,
and your code converts. Small hashes (up to 128 fields of up to 64 bytes, by default) are
stored as a compact **listpack**, so a hash per object costs little memory.

### A field that expires

Until Redis 7.4 only keys could expire. A promo code, a one-time token or a cached
attribute inside a hash had to be cleaned up by your code. Redis 8 gives fields their own
expiry: the field disappears on time and the rest of the hash stays.

```python
r.hset("event:1", "promo", "EARLYBIRD")
r.hexpire("event:1", 3600, "promo")         # HEXPIRE event:1 3600 FIELDS 1 promo
r.httl("event:1", "promo", "name")          # [3600, -1]
```

`HTTL` answers per field like TTL does per key: seconds left, −1 for a field without
expiry, −2 for a field that doesn't exist. `HSETEX` writes fields and their expiry in one
command. An `EXPIRE` on the key would take the whole event.

## Common traps

- **HGETALL, change, HSET everything back.** It works in a test and loses updates under
  concurrency, like GET-then-SET on a string.
- **EXPIRE on the key** to make the promo expire: the event goes with it.

## Try it

Change the starter so that:

1. events 1 to 3 are hashes at `event:<id>`, one field per attribute,
2. two tickets for event 1 are sold by changing only its `seats` field (120 to 118),
3. event 1 gets a field `promo` = `EARLYBIRD` that expires in one hour, while the event
   itself does not expire,
4. the last line reports `seats`, and `promo_ttl` and `name_ttl` as HTTL returns them.

### What to look for

The Keys tab shows three hashes with no TTL. The program's report shows the promo field
with about 3600 seconds left and the name field with −1.
