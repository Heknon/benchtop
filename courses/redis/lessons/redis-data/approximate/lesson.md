---
title: Counting and filtering approximately
summary: Count 100,000 distinct visitors in 12 KB with a HyperLogLog, and answer "did we issue this code?" with a Bloom filter, knowing what each gets wrong.
kind: code
minutes: 8
stage: options
concepts: [hyperloglog, bloom]
assumes: [Your first keys]
sources:
- "target/redis/src/hyperloglog.c#pfaddCommand"
- "target/redis-py/redis/commands/bf/commands.py#BFCommands"
- "docs/evidence/client_patterns.py"
runtime: {timeout: 40}
redis:
  topology: standalone
  modules: true
checks:
- id: hll
  type: keys
  title: "`visitors:today` is a HyperLogLog, not a set"
  pattern: "visitors:today"
  count: 1
  key_type: string
  hint: "A set stores every member; it grows with the number of visitors."
- id: pfadd
  type: commands
  title: Visitors were counted with PFCOUNT
  cmd: PFCOUNT
  args: ["visitors:today"]
  count: {min: 1}
- id: unique
  type: report
  title: "The distinct-visitor count is within 2% of 100,000"
  json: {unique: {min: 98000, max: 102000}}
- id: small
  type: report
  title: "The visitor count takes less than 20 KB"
  json: {visitors_bytes: {max: 20000}}
  hint: Report `r.memory_usage('visitors:today')`.
- id: bloom
  type: keys
  title: "`codes:issued` is a Bloom filter"
  pattern: "codes:issued"
  count: 1
  key_type: MBbloom--
- id: reserve
  type: commands
  title: The filter was sized for 1% false positives
  cmd: [BF.RESERVE, BF.INSERT]
  args: "(?i)^codes:issued (0?\\.01( |$)|.*\\bERROR 0?\\.01( |$))"
  err: none
  count: {min: 1}
  fail: "`codes:issued` was never created with an error rate of 0.01: no successful `BF.RESERVE codes:issued 0.01 ...` (or `BF.INSERT ... ERROR 0.01`)."
  hint: "BF.ADD on a missing key creates a filter with default settings; BF.RESERVE (or BF.INSERT with ERROR) chooses the error rate and capacity."
- id: no-false-negatives
  type: report
  title: Every issued code is recognised
  json: {real_found: 2000}
  hint: A Bloom filter never says "no" to something that was added.
- id: false-positives
  type: report
  title: "Fewer than 2.5% of the codes never issued are let through"
  json: {fake_found: {max: 50}}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Run the starter and look at `visitors_bytes`: what does a set of 100,000 ids cost?"
- "`r.pfadd(key, *items)` and `r.pfcount(key)`; HyperLogLogs are stored as strings."
- "`r.bf().reserve(key, 0.01, 10_000)`, then `r.bf().madd(key, *codes)` and `r.bf().mexists(key, *codes)`."
---

Two questions come up constantly on a high-traffic ticketing site: *How many unique visitors opened the site today?* and *Is this voucher code one we actually issued?*

If you answer both with Redis sets (`SADD`), Redis has to store every visitor ID and every code in full. A set of 100,000 visitor IDs uses roughly 5 MB of RAM—multiply that by every page and every day of the month, and analytics alone eats gigabytes of memory.

When a tiny, bounded error rate is acceptable, **probabilistic data structures** trade exactness for dramatic memory savings: fixed kilobytes instead of megabytes.

### HyperLogLog: counting distinct items in 12 KB

A **HyperLogLog** (HLL) estimates cardinality (how many *unique* items were seen) without storing the items themselves. Under the hood, Redis hashes each added value into a 64-bit hash, uses the first 14 bits to pick one of **16,384 registers**, and stores the longest run of leading zero bits seen in the remaining bits. Seeing a run of 20 leading zeros is roughly a 1-in-a-million event, so combining the harmonic mean across all 16,384 registers yields a surprisingly tight cardinality estimate.

The key properties of a HyperLogLog:

- **Fixed memory ceiling:** at most 12 KB of dense register data (about 14 KB including Redis key overhead), whether you count 10,000 visitors or 100 million.
- **0.81% standard error:** 100,000 distinct visitors typically reports within ±1,000 of the true count.
- **Composable:** `PFMERGE week day:1 day:2 ...` combines multiple HLLs into a deduplicated union without double-counting visitors who came back on multiple days.
- **Count only:** an HLL cannot list its members or answer whether a specific visitor was seen.

```python
r.pfadd("visitors:today", "visitor-17", "visitor-912")   # duplicates don't change the count
r.pfcount("visitors:today")                              # approximate unique count
```

Because Redis stores HLLs internally using the string key type, `TYPE visitors:today` reports `string`.

### Bloom filters: fast negative checks before hitting the database

A **Bloom filter** tests set membership with an asymmetric guarantee: it says either **"definitely not in the set"** (0% false negatives) or **"probably in the set"** (tunable false-positive rate).

Internally, a Bloom filter is a bit array paired with `k` hash functions. Adding an item sets its `k` bit positions to `1`. Checking an item inspects those same `k` bits: if *any* bit is `0`, the item was definitely never added; if all `k` bits are `1`, it was probably added—or other items happened to flip those same bits.

```text
Bloom filter (bit array, k hashes per item)
  BF.ADD V0001 -> sets bits [2, 5, 9]
  BF.EXISTS V0001 -> bits [2, 5, 9] all 1  -> "probably yes"
  BF.EXISTS V9999 -> bit  [7] is 0         -> "definitely no"
```

| Property | Redis set | Bloom filter (1% error rate) |
|---|---|---|
| Memory for 10,000 codes | Grows with key length + set overhead | ~1.2 bytes per item (~12 KB total) |
| False positives ("yes" when absent) | Never | ~1% (tunable via `BF.RESERVE`) |
| False negatives ("no" when present) | Never | Never |
| Delete an item | Yes (`SREM`) | No (use a Cuckoo filter if you need deletes) |

Always size a Bloom filter up front with `BF.RESERVE` before adding items:

```python
r.bf().reserve("codes:issued", 0.01, 10_000)         # 1% false positives, capacity 10,000
r.bf().madd("codes:issued", "V0001", "V0002")
r.bf().mexists("codes:issued", "V0001", "V9999")     # [1, 0]
```

Bloom filters shine as a **front-door guard**: a `"no"` immediately rejects bogus voucher codes without touching your database, while a `"yes"` (including the rare 1% false positive) falls through to the authoritative database lookup.

## Common traps

- **Using a `SET` "just to be exact" for dashboard counters.** Storing 100,000 IDs costs ~5 MB per bucket to get 100,000 instead of 100,420—precision no dashboard needs.
- **Calling `BF.ADD` or `BF.MADD` without `BF.RESERVE` first.** Auto-created Bloom filters default to a capacity of 100 items. As you add 10,000 codes, Redis stacks multiple scaling sub-filters, wasting memory and slowing every lookup.
- **Trusting a Bloom `"yes"` without a backing check.** A Bloom filter only guarantees that `"no"` is final; `"yes"` means "check the database".

## Try it

`today.py` generates 150,000 page views from 100,000 distinct visitors, 10,000 issued voucher codes, and a test set of 2,000 real codes plus 2,000 never-issued codes. Right now, `main.py` stores both `visitors:today` and `codes:issued` in plain Redis sets.

Update `main.py` so that:

1. `visitors:today` uses a HyperLogLog (`r.pfadd` and `r.pfcount`) instead of `r.sadd` and `r.scard`.
2. `codes:issued` is reserved as a Bloom filter for `10_000` items at a `0.01` (1%) false-positive rate with `r.bf().reserve(...)`, populated with `r.bf().madd(...)`, and queried with `r.bf().mexists(...)`.

### What to look for

Run the starter first and note `visitors_bytes`—roughly 5 MB for a single day's visitors. After your change, `visitors_bytes` drops below 20 KB (around 14 KB), `unique` is within 2% of 100,000, `real_found` is exactly `2000` (zero false negatives), and `fake_found` is a small handful (around 20, well under 50).

