---
title: Locks when both sites accept writes
summary: Two box offices in two sites hold seats at the same moment. With active-active replication each site grants the lock; give every seat a home site so only one can.
kind: code
minutes: 10
stage: failure
concepts: [active-active, distributed-locks]
assumes: [Holding a seat with a lock]
sources:
- "docs/evidence/multisite.py"
- "target/redis/src/t_string.c#setGenericCommand"
runtime: {timeout: 40}
redis:
  topology: sites
  sites: {mode: active, delay_ms: 300, counters: merge}
checks:
- id: bookings
  type: keys
  title: "Each of the 40 seats is booked exactly once (40 `booked:*` keys)"
  pattern: "booked:*"
  count: 40
  hint: "`SET seat:N ... NX` only knows about its own site. The other site's hold arrives 300 ms later, after both box offices have already booked the seat."
- id: home-a
  type: commands
  title: Holds for site A's seats were taken on site A
  cmd: SET
  args: ["~^seat:"]
  node: site-a
  err: none
- id: home-b
  type: commands
  title: Holds for site B's seats were taken on site B
  cmd: SET
  args: ["~^seat:"]
  node: site-b
  err: none
- id: report
  type: report
  title: "Your report says no seat was booked twice"
  json: {double: 0}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Give every seat one home site, for example even seats on site A and odd seats on site B, and take every hold for a seat on its home site, whichever site the box office is in."
- "A box office in site B then writes to site A for half the seats. That costs a WAN round trip per hold, in exchange for one site deciding."
- "The bookings themselves (`booked:<office>:<seat>`) can stay local: each office writes its own keys, so the two sites never write the same key."
---

**Active-active** means both sites take writes for the same keys and replicate them to each
other. Any site can serve the user nearest to it, and a site can lose its link and carry on.
The price is conflicts: two sites can change the same key before either has heard of the
other's change.

Open-source Redis has no active-active replication. Redis Enterprise does (Active-Active
databases, built on CRDTs). This lab **simulates** it with a sync agent between two
independent servers:

- every write on one site is applied on the other after the WAN delay (300 ms here);
- when both sites wrote the same key within that window, the **last writer wins**;
- `INCRBY` and friends are merged as deltas, like a CRDT counter.

This is one rule per key, decided by when the agent saw each write. Redis Enterprise's
Active-Active is documented as resolving conflicts per data type with CRDTs: counters merge
increments, sets and hashes merge members and fields, strings fall back to last writer wins,
and the order of writes is tracked with vector clocks rather than wall-clock time. The lab
does not run Redis Enterprise, so nothing here measures it. The point of this lesson holds
for any active-active system: **a lock taken on one site is not seen by the other until it
has replicated.**

```text
t=0 ms    site A: SET seat:7 office-a NX PX 30000 -> OK
t=40 ms   site B: SET seat:7 office-b NX PX 30000 -> OK
          (A's hold has not reached B yet)
t=300 ms  the holds cross; last writer wins:
          seat:7 = office-b on both sites,
          but office-a has already sold seat 7 too
```

| Environment variable | What it is |
|---|---|
| `SITE_A_URL` | the Redis in site A |
| `SITE_B_URL` | the Redis in site B |

### The task

`main.py` runs two box offices at once, `office-a` connected to site A and `office-b` to
site B. Each tries to hold all 40 seats, in the same order, and books the ones it gets
(`booked:<office>:<seat>`). Today both offices book almost every seat.

Change how holds are taken so that every seat is booked by exactly one office, with both
sites still accepting writes. Keep the report line: `double` counts the seats both offices
booked.

### What to notice in the results

In **Topology** the sync agent's counters show the writes it shipped between the sites. In
**Commands**, every `SET seat:N` that succeeded is on that seat's home site: no two sites
ever write the same seat key, so last-writer-wins never has to choose between two holds.
That is the usual answer for anything lock-like in an active-active design: give each lock
one owner site (or keep locks out of the active-active data entirely).
