---
title: Choosing an eviction policy
summary: One Redis holds a cache and the sessions people are logged in with. Pick the policy that evicts the cache and never a session.
kind: config
minutes: 9
stage: options
concepts: [maxmemory-eviction]
assumes: [Measuring memory]
filename: redis.conf
sources:
- "target/redis/src/evict.c#performEvictions"
- "target/redis/redis.conf:1189"
- "docs/evidence/memory.py"
runtime: {timeout: 40}
config: {program: workload.py}
redis:
  topology: standalone
  config: {maxmemory: 8mb, maxmemory-samples: 10}
checks:
- id: policy
  type: config
  title: The policy you chose is in effect
  key: maxmemory-policy
  equals: "~^(volatile-lru|volatile-lfu|volatile-ttl|volatile-random)$"
  hint: "Which policies only ever pick keys that have a TTL? Their names start with `volatile-`."
- id: sessions
  type: keys
  title: All 2,000 sessions are still there after the cache flood
  pattern: "session:*"
  count: 2000
- id: evicted
  type: info
  title: Redis made room by evicting (the cache had to give way)
  section: stats
  field: evicted_keys
  range: {min: 1}
  hint: "`noeviction` keeps everything and refuses new writes when memory is full: the cache stops working instead."
- id: cache-works
  type: keys
  title: The cache still holds recent pages
  pattern: "cache:*"
  count: {min: 200}
- id: exit
  type: exit
  title: The workload finished without errors (no OOM refusals)
  hint: "With `noeviction`, every write past `maxmemory` fails with `OOM command not allowed`."
hints:
- "The workload writes sessions without a TTL (they live until the user logs out) and cache entries with a TTL."
- "`allkeys-lru` picks among all keys, sessions included. `volatile-lru` only among keys with a TTL."
- "The only line you need: `maxmemory-policy volatile-lru` (or `volatile-lfu`)."
---

When `used_memory` reaches `maxmemory`, Redis applies its **eviction policy** before each
write that needs memory. The policy decides two things: *which keys are candidates*, and
*how one is picked* among a sample of them.

| Policy | Candidates | Picks |
|---|---|---|
| `noeviction` (the default) | none | nothing: writes fail with `OOM command not allowed`, reads still work |
| `allkeys-lru` | every key | the least recently used |
| `allkeys-lfu` | every key | the least frequently used |
| `allkeys-random` | every key | any |
| `volatile-lru`, `volatile-lfu`, `volatile-random` | keys with a TTL | as above |
| `volatile-ttl` | keys with a TTL | the one closest to expiring |

LRU and LFU are approximations: Redis samples `maxmemory-samples` keys (5 by default) and
evicts the best candidate among them. More samples is more accurate and more CPU.

A Redis used only as a cache wants `allkeys-lru` or `allkeys-lfu`: everything is
disposable. A Redis that also holds data you cannot lose (sessions, carts, locks, queues)
needs a policy that can tell them apart, and the only signal Redis has is the TTL. With a
`volatile-*` policy, keys without a TTL are never evicted. If memory fills with them,
writes fail exactly as with `noeviction`, so size `maxmemory` for them.

### The task

This run's Redis has `maxmemory 8mb`. The workload (`workload.py`, read-only) logs in
2,000 people (sessions **without** a TTL: they last until logout), then caches pages
**with** a TTL until it has written far more than 8 MB.

Write the `redis.conf` directives that keep every session while the cache gives way.
The starter's policy logs people out.

### What to notice in the results

The workload prints how many sessions survived and the server's `evicted_keys`. Try
`noeviction` too: the run fails, and the Commands tab shows `OOM` errors on `SET cache:*`.
