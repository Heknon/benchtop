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

A traffic spike hits gigtix's concert pages. The page cache fills Redis's memory budget,
and suddenly logged-in customers are kicked back to the login screen mid-checkout. The
cache did its job, but it pushed user sessions out of RAM to make room.

This happens whenever one Redis instance holds both disposable cache entries and state you
cannot afford to drop (sessions, shopping carts, distributed locks, rate-limit counters)
and uses the wrong `maxmemory-policy`.

## How Redis picks a key to evict

Whenever a write command arrives and `used_memory` is at or above `maxmemory`, Redis runs
its eviction loop before executing the command. The policy answers two questions: *which
keys are eligible* and *which eligible key gets dropped*:

```text
write arrives, used_memory >= maxmemory
   │
   ▼
policy? ── noeviction ──────────► -OOM error (reads still OK)
   │
   ├── allkeys-* ──► sample from ALL keys (sessions + cache)
   │
   └── volatile-* ─► sample ONLY keys with a TTL (cache only)
                        │
                        └─ none have a TTL? ──► -OOM error
```

| Policy | Eligible keys | Eviction rule |
|---|---|---|
| `noeviction` (default) | none | refuses memory-growing writes with `-OOM`; reads and deletes keep working |
| `allkeys-lru` | every key | approximated least recently used |
| `allkeys-lfu` | every key | approximated least frequently used |
| `allkeys-random` | every key | random key |
| `volatile-lru` | keys with a TTL | approximated least recently used |
| `volatile-lfu` | keys with a TTL | approximated least frequently used |
| `volatile-random` | keys with a TTL | random key with a TTL |
| `volatile-ttl` | keys with a TTL | key with the shortest remaining TTL |

Redis does not maintain a global sorted list of every key's access time — that would cost
too much memory and CPU. Instead, LRU and LFU are **approximated**: Redis samples
`maxmemory-samples` keys (5 by default; 10 in this lab), maintains a small eviction pool,
and evicts the best candidate from that sample. Raising `maxmemory-samples` improves
accuracy at the cost of extra CPU per eviction.

## The `volatile-*` contract

Redis has no concept of "session" versus "cache" — the **only** signal an eviction policy
can inspect is whether a key has a TTL.

- For a pure cache where every key can be recomputed, choose `allkeys-lru` (recency) or
  `allkeys-lfu` (frequency, which resists one-off scan bursts).
- For a mixed instance, choose a `volatile-*` policy and enforce a strict convention:
  disposable cache keys always get a TTL, and protected keys get **no TTL**.

> [!WARNING]
> A `volatile-*` policy only protects keys that have **no TTL**. If you attach a TTL to
> sessions as well, `volatile-lru` will evict sessions right alongside cache entries. And
> if non-expiring keys eventually fill all of `maxmemory`, Redis has nothing left to evict
> and falls back to returning `-OOM` errors on writes.

## Common traps

- **Using `allkeys-lru` on a shared instance.** Even active sessions can lose a sampling
  draw against a flood of freshly written cache pages, logging users out unpredictably.
- **Choosing `noeviction` to protect sessions.** Sessions survive, but as soon as the
  cache fills `maxmemory`, every new `SET cache:*` throws an `OOM` error and the workload
  crashes.
- **Putting a TTL on protected keys under `volatile-*`.** Any key in the expiry table is
  fair game for `volatile-*` eviction, regardless of how long its TTL is. In production,
  when you need TTLs on both sessions and cache, put them on separate Redis instances.

## Try it

This lab's Redis runs with `maxmemory 8mb` and `maxmemory-samples 10`. The read-only
workload (`workload.py`) writes 2,000 `session:*` keys **without** a TTL, then floods the
server with 12,000 `cache:page:*` keys (about 25 MB total) **with** a 300-second TTL.

1. Run the starter `redis.conf` (`maxmemory-policy allkeys-lru`) and watch how many
   sessions disappear during the cache flood.
2. Update `redis.conf` with a policy that evicts cache pages while keeping every session
   intact.
3. Optional experiment: try `maxmemory-policy noeviction` once to see the `OOM` failure
   in the Commands tab, then switch back to your working policy.

### What to look for

`workload.py` should print `sessions left: 2000 of 2000`, `evicted_keys` well above zero,
and finish with exit code 0. In the Keys tab, all 2,000 `session:*` keys remain alongside
hundreds of recent `cache:page:*` keys.

