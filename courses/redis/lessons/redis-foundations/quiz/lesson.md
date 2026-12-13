---
title: "Redis from zero: check yourself"
summary: Pick the type for a few common access patterns, name keys so they can be found, and read TTL's answers.
kind: quiz
minutes: 5
stage: judgment
concepts: [key-naming, data-types-choice, niche-types]
assumes: [Your first keys]
sources:
- "target/redis/redis.conf"
- "target/redis/src/db.c#typeCommand"
- "target/redis/src/bitops.c#setbitCommand"
- "target/redis/src/geo.c#geosearchCommand"
quiz:
  questions:
  - id: profile
    prompt: |
      A user profile has 12 fields (name, email, plan, ...). Pages read one or two
      fields; the billing job changes `plan` several times a day. Which way of
      storing profiles fits best?
    options:
    - {id: json-string, label: "One string per user holding the profile as JSON, rewritten on each change"}
    - {id: hash, label: "One hash per user, `user:<id>`, with a field for each attribute"}
    - {id: big-hash, label: "One hash for all users, a field per user holding that user's JSON"}
    - {id: keys, label: "Twelve separate string keys per user, one for each attribute"}
    answer: hash
    explanation: "A hash reads and writes single fields (HGET, HSET, HINCRBY) without touching the rest, and a small hash is stored compactly (a listpack, up to 128 fields by default: `hash-max-listpack-entries`). A JSON string must be read, parsed and rewritten whole for every change, which is also a read-modify-write race. One hash for all users makes a single huge key that can't expire per user and sits on one shard. Twelve keys per user works but costs a key's overhead twelve times and can't be read in one command."
  - id: recent
    prompt: |
      The site shows each user their last 50 actions, newest first. Older
      actions can be dropped. Which structure and commands?
    options:
    - {id: set, label: "A set per user: SADD each action, SMEMBERS to show them"}
    - {id: list, label: "A list per user: LPUSH each action, LTRIM to 50, LRANGE to show"}
    - {id: string, label: "A string per user: append each action to a JSON array in it"}
    - {id: hash, label: "A hash per user: one field per action, keyed by its timestamp"}
    answer: list
    explanation: "A list keeps insertion order, LPUSH adds at the head and `LTRIM key 0 49` drops the rest in one cheap command; `LRANGE key 0 49` reads them newest first. A set has no order and drops repeated actions. A hash has no order either and nothing that trims it. A JSON array in a string grows without limit unless you read, trim and rewrite it, which races with concurrent writers."
  - id: scan-pattern
    prompt: |
      Keys follow `object:id[:part]`. Redis holds `cart:ana`, `cart:ben` (hashes),
      `cart:ana:coupon` (a string) and `carts:archived` (a list). You want every
      user's cart hash and nothing else from `SCAN MATCH <pattern>`. Which pattern?
    options:
    - {id: star, label: "`cart*`, because it starts with the object name and nothing else"}
    - {id: colon, label: "`cart:*`, because the colon stops the wildcard at the next segment"}
    - {id: question, label: "`cart:?*`, because `?` requires a user id after the colon"}
    - {id: none, label: "None of them alone: a glob `*` matches colons too, so check TYPE"}
    answer: none
    explanation: "MATCH is a glob, and `*` matches any characters, colons included: `cart:*` returns `cart:ana:coupon` too, and `cart*` also returns `carts:archived`. SCAN has a TYPE option (`SCAN 0 MATCH cart:* TYPE hash`), or you filter in your code; better still, choose names where one prefix holds one kind of data (`coupon:ana` instead of `cart:ana:coupon`)."
  - id: couriers
    prompt: |
      A delivery app tracks the last position of 20,000 couriers, updated every
      few seconds, and needs "couriers within 2 km of this restaurant" in a few
      milliseconds. What fits best?
    options:
    - {id: hash, label: "A hash per courier with `lat` and `lon`, filtered by distance in the app"}
    - {id: geo, label: "A geospatial index: GEOADD each position, GEOSEARCH by radius"}
    - {id: stream, label: "A stream per courier: XADD each position, XREVRANGE for the latest"}
    - {id: bitmap, label: "A bitmap per map tile, with one bit set for each courier inside it"}
    answer: geo
    explanation: "A geospatial index is a sorted set whose scores encode positions (geohashes); GEOADD updates a member in place and GEOSEARCH ... BYRADIUS 2 km answers from the index without reading every courier. Hashes force the app to read 20,000 positions per query. A stream per courier keeps history nobody asked for and still needs every courier read. Bitmaps record a yes/no per offset, not positions."
  - id: active-days
    prompt: |
      User ids are integers up to 10 million. You need, for each day, how many
      users were active, and which users were active on all of the last 7 days,
      in under 10 MB in all. What fits?
    options:
    - {id: sets, label: "A set per day of active user ids, then SINTER over seven days"}
    - {id: hll, label: "A HyperLogLog per day: PFADD each user id, PFCOUNT for the count"}
    - {id: bitmap, label: "A bitmap per day: SETBIT at the user id, BITCOUNT and BITOP AND"}
    - {id: zset, label: "A sorted set per user, scored by the day of each of their visits"}
    answer: bitmap
    explanation: "A bitmap with one bit per possible id is 10 million bits, 1.25 MB per day, about 8.75 MB for seven; BITCOUNT counts a day and BITOP AND of seven days gives users active on all of them. Sets answer the same questions exactly but cost tens of bytes per member, hundreds of MB for millions of users. A HyperLogLog counts distinct users in 12 KB but can't list or intersect them exactly. A sorted set per user means 10 million keys and a scan to answer either question."
  - id: ttl-after-set
    prompt: |
      `session:9f2c` was written with `SET session:9f2c ana EX 1800`. A minute
      later another part of the code runs `SET session:9f2c ben`. What does
      `TTL session:9f2c` return now? Type the number.
    input: text
    answer: "-1"
    accept: ["-1", "minus 1", "minus one", "−1"]
    explanation: "A plain SET replaces the key, expiry included, so the key exists with no expiry: TTL returns −1. −2 would mean the key doesn't exist. To keep the TTL, the second write needs `KEEPTTL` (or its own `EX`)."
---

Good Redis design comes down to three habits you practiced across this track:

1. **Match the data structure to the access pattern.** Think about how you read,
   update, bound memory, and avoid read-modify-write races — not just what looks
   familiar in JSON.
2. **Treat the keyspace as one flat namespace.** Key names determine how safely you can
   isolate services, filter with glob patterns, and inspect types.
3. **Track key-level metadata.** Lifetimes live on keys, and some commands replace keys
   whole while others mutate them in place.

These six questions test those instincts. Two of them introduce specialized Redis
structures (geospatial indexes and bitmaps) that fit a narrow class of problems
extremely well and are the wrong tool almost everywhere else — reason from memory
footprint and query shape to spot when they shine.

