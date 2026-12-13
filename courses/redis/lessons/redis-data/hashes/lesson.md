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

When you store a ticketed event as a JSON string under `event:1`, reading it is easy—until two customers buy seats at the same time. To subtract 2 from `seats`, each app server has to `GET` the whole JSON blob, parse it, decrement `seats` in Python, re-serialise it, and `SET` it back. That is two network round trips and a classic read-modify-write race: whichever writer runs `SET` last silently overwrites the other sale.

You could split every attribute into its own key (`event:1:name`, `event:1:seats`, `event:1:price`), which avoids the race on `seats`, but now a single object is scattered across half a dozen keys—you lose atomic grouping and pay per-key metadata overhead for every field.

A **hash** solves both problems. It is a single Redis key that maps field names to string values, like a flat Python dictionary stored inside Redis, where individual fields can be read, updated, or expired in place.

```text
JSON string (event:1)            Hash (event:1)
  GET  -> parse -> seats-2         HINCRBY event:1 seats -2
  SET  <- dump  (race!)              -> 118 (atomic, 1 trip)
```

### How hashes work under the hood

Redis encodes small hashes (by default up to 128 fields, each value up to 64 bytes) as a compact, contiguous **listpack** in memory rather than a full hash table. That makes storing one hash per object very memory-efficient compared to creating separate string keys for every attribute. Once a hash grows past those thresholds, Redis automatically converts it to a hash table so lookups stay O(1).

| Command | redis-py | What it does |
|---|---|---|
| `HSET key f v [f v ...]` | `r.hset(key, mapping=d)` | Set one or more fields (other fields stay untouched) |
| `HGET key f` / `HMGET` | `r.hget(key, f)` / `r.hmget(key, [...])` | Read one or several specific fields |
| `HGETALL key` | `r.hgetall(key)` | Read every field as a `dict[str, str]` |
| `HINCRBY key f n` | `r.hincrby(key, f, n)` | Add `n` (positive or negative) to an integer field atomically |
| `HDEL key f` | `r.hdel(key, f)` | Remove one or more fields |

Just like string keys, every hash field value in Redis is stored as a string—even if you pass integers in `mapping`. `r.hgetall("event:1")` returns `{"seats": "118", "price": "35", ...}`, so convert to `int` when reading. `HINCRBY` parses the field as a 64-bit signed integer on the server, adds the delta atomically, and returns the new integer directly:

```python
r.hset("event:1", mapping={"name": "Blue Note Trio", "seats": 120})
remaining = r.hincrby("event:1", "seats", -2)   # 118 (int, atomic)
r.hget("event:1", "seats")                      # "118" (str)
```

### Expiring a single field

For years, Redis could only attach a TTL to an entire key. If an event hash held a temporary `promo` code or a short-lived session flag, you either had to move that field into a separate key or build a background job to clean it up.

Redis 8 adds **per-field expiration**. You can attach a TTL to one field inside a hash while the rest of the hash lives on untouched:

```text
event:1  (no TTL on key)
  name   -> "Blue Note Trio"   (TTL: -1, never expires)
  venue  -> "Hot Clube"        (TTL: -1)
  date   -> "2026-12-19"       (TTL: -1)
  price  -> "35"               (TTL: -1)
  seats  -> "118"              (TTL: -1)
  promo  -> "EARLYBIRD"        (TTL: 3600s, expires alone)
```

In `redis-py`, `hexpire` sets a TTL on one or more fields, and `httl` inspects them:

```python
r.hset("event:1", "promo", "EARLYBIRD")
r.hexpire("event:1", 3600, "promo")         # HEXPIRE event:1 3600 FIELDS 1 promo
r.httl("event:1", "promo", "name")          # [3600, -1]
```

`HTTL` follows the same sentinel conventions as `TTL`: positive seconds remaining, `-1` if the field exists with no expiry, and `-2` if the field (or key) does not exist. You can also use `HSETEX` to write fields and set their expiry in a single command.

> [!NOTE]
> Calling `r.expire("event:1", 3600)` sets a TTL on the whole hash key, which deletes the entire event after an hour. Always use `hexpire` (or `hsetex`) when only one field should expire.

## Common traps

- **Read-modify-write with `HGETALL` and `HSET`.** Pulling the whole hash into Python, subtracting 2 from `seats`, and writing it back works in single-threaded tests and silently loses updates when two requests sell seats concurrently. Use `HINCRBY` to update numeric fields in place.
- **Calling `EXPIRE` on the hash key instead of `HEXPIRE` on the field.** Key-level expiry deletes every field in the hash when the timer runs out, taking the event down with its promo code.
- **Forgetting that `HGETALL` returns strings.** Comparing `event["seats"] == 118` is always `False` because Redis returns `"118"`. `HINCRBY` and `HTTL`, however, return integers.

## Try it

Right now, `main.py` stores each event in `EVENTS` as a JSON string with `r.set(...)` and prints `None` for all three report fields. Change it so that:

1. Events 1, 2, and 3 are stored as hashes at `event:1`, `event:2`, and `event:3`, one field per attribute, with no TTL on the keys.
2. Two tickets for `event:1` are sold by decrementing its `seats` field in place (from 120 to 118) with `HINCRBY`.
3. `event:1` gets a `promo` field set to `"EARLYBIRD"` that expires in 3,600 seconds (one hour), while the rest of `event:1` does not expire.
4. The final JSON line reports `seats`, `promo_ttl`, and `name_ttl` (using the values returned by `HINCRBY` and `HTTL`).

### What to look for

In the Keys tab, `event:1`, `event:2`, and `event:3` appear as hashes with no key-level TTL. Your program's final JSON report shows `seats` at `118`, `promo_ttl` near `3600`, and `name_ttl` at `-1`.

