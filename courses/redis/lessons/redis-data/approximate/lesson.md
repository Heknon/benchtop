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

Two questions the ticketing site asks all day: how many different people visited today,
and is this voucher code one we issued? Exact answers mean storing every visitor id and
every code. A set of this lesson's 100,000 visitor ids takes about 5 MB (5,048,672 bytes
measured on this lab), per page, per day, and it grows with every new visitor.

Some questions tolerate a small, known error in exchange for a fixed, tiny size.

### HyperLogLog: distinct counts

A **HyperLogLog** estimates how many distinct items were added, without storing them. It
hashes each item and keeps, in 16,384 small registers, the longest run of leading zero
bits seen; from those it estimates the count. It never uses more than 12 KB, and its
standard error is 0.81%.

```python
r.pfadd("visitors:today", "visitor-17", "visitor-912")   # adding again changes nothing
r.pfcount("visitors:today")                              # about the number of distinct ids
```

In the evidence run, 100,000 distinct ids gave `PFCOUNT` 100,420, in 14,368 bytes.
`PFMERGE` combines several (days into a week). It can't list the visitors or tell whether
a given one was counted.

### Bloom filters: "have I seen this?"

A **Bloom filter** answers membership with two possible answers: "definitely not added" or
"probably added". It sets a few bits per item (k hash functions over a bit array); an item
whose bits are all set was probably added, and the chance that an unseen item's bits are
all set by others is the **false-positive rate** you size it for.

```text
BF.RESERVE codes:issued 0.01 10000    1% false positives at 10,000 items
BF.MADD    codes:issued V0001 V0002 ...
BF.MEXISTS codes:issued V0001 V9999 -> 1 0
```

| | Set | Bloom filter |
|---|---|---|
| Memory for 10,000 codes | grows per member | about 1.2 bytes per item at 1% |
| Says "yes" to something not added | never | about 1% of the time |
| Says "no" to something added | never | never |
| Remove an item | yes | no (a Cuckoo filter can) |

Use one where a false "yes" is cheap and caught later (look the voucher up in the
database), and a "no" saves the expensive lookup. Adding more items than the reserved
capacity makes the filter grow a new layer, which keeps the error rate but costs more
lookups.

## Common traps

- **A set "because it is exact".** Exact, and hundreds of times bigger for a number nobody needs
  to the last visitor.
- **BF.ADD without BF.RESERVE.** The default filter is sized for 100 items; it grows to
  cope, slower and larger than one sized up front.
- **Treating "probably" as "yes".** A Bloom "yes" still needs the real check.

## Try it

`today.py` provides today's 150,000 page views (100,000 distinct visitors), the 10,000
issued voucher codes, and 2,000 issued plus 2,000 never-issued codes to check. Change the
starter so that visitors are counted in a HyperLogLog at `visitors:today`, and codes are
checked against a Bloom filter at `codes:issued` reserved for 10,000 codes at 1%.

### What to look for

The starter's set of visitors takes several MB. Yours reports a count within a percent or
so of 100,000 in about 14 KB, all 2,000 issued codes found, and a handful of never-issued
codes let through.
