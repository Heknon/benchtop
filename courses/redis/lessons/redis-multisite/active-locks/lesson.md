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

With a single primary, every write from site B pays a WAN round trip, and a cut transatlantic link halts writes in the standby region. **Active-active** replication removes that bottleneck: both sites accept writes locally and replicate changes to each other asynchronously in the background.

Local writes come at a price: **concurrent conflicts**. Whenever two sites mutate the same key within the WAN replication window, neither site knows about the other's write before acknowledging its own caller.

> [!NOTE]
> Open-source Redis has no built-in active-active replication. Redis Enterprise offers Active-Active databases documented as resolving conflicts per data type with CRDTs (merging counter increments, set members, and hash fields, falling back to last-writer-wins on strings, and ordering updates with vector clocks). This lab does not run Redis Enterprise; it **simulates** active-active with a sync agent between two independent open-source Redis servers: every write on one site replicates to the other after a 300 ms delay, same-key conflicts resolve by **last writer wins** based on when the agent observed each write, and `INCRBY`-style counters merge as deltas.

## Why active-active breaks mutual exclusion

The lock failure you are about to see is not a quirk of this simulation — it is fundamental to *any* asynchronously replicated active-active system, CRDT or otherwise. Mutual exclusion requires a single point of linearization so that at most one contender sees "key did not exist" and wins the lock.

When both box offices execute `SET seat:7 <office> NX PX 30000` against their local Redis, each site checks only its own local memory. Site A sees no `seat:7` and answers `OK`. Forty milliseconds later — long before site A's write crosses the 300 ms WAN — site B also sees no `seat:7` and answers `OK`:

```text
t=0 ms    site A: SET seat:7 office-a NX PX 30000 -> OK
t=40 ms   site B: SET seat:7 office-b NX PX 30000 -> OK
          (site A's hold is still in flight over the WAN)
t=300 ms  writes cross; last writer wins:
          seat:7 = office-b on both sites,
          but office-a already booked seat 7
```

Both box offices proceed to book seat 7. By the time replication reconciles `seat:7` to a single winner, both customers already hold confirmed tickets.

## Restoring a single authority with home-site ownership

To preserve mutual exclusion without giving up active-active writes across the system, assign every lockable resource a deterministic **home site** — for example, even-numbered seats belong to site A and odd-numbered seats belong to site B:

```python
def home_site(seat: int) -> redis.Redis:
    return site_a if seat % 2 == 0 else site_b
```

Whichever region a box office runs in, it always acquires `seat:{seat}` on `home_site(seat)`. Now only one Redis instance ever evaluates `SET seat:7 ... NX`, restoring strict mutual exclusion. Half the holds cross the WAN (a deliberate latency trade-off for correctness), while both sites still serve half the seats locally.

Meanwhile, the booking records themselves (`booked:<office>:<seat>`) include the office name in the key. Because `office-a` and `office-b` never write the same booking key, those writes cannot conflict and can stay completely local.

| Environment variable | What it is |
|---|---|
| `SITE_A_URL` | Site A's Redis (active primary, 300 ms sync to site B) |
| `SITE_B_URL` | Site B's Redis (active primary, 300 ms sync to site A) |

## Try it

`main.py` starts two concurrent box offices: `office-a` connected to site A and `office-b` connected to site B. Both race to hold and book all 40 seats (`seat:1` through `seat:40`) in the same order. Right now both offices book almost every seat twice.

Update `main.py` so that:

1. Every seat has a deterministic home site split across both sites (so both `site-a` and `site-b` grant holds).
2. Both `office-a` and `office-b` take `SET seat:{seat} ... NX PX 30000` on that seat's home site, while still writing `booked:{name}:{seat}` locally.
3. Keep the final JSON line reporting `a`, `b`, and `double` (which must be `0`).

### What to look for

In **Topology**, the sync agent counters show writes replicating in both directions. In **Commands**, every `SET seat:N` command lands exclusively on that seat's home site, split across `site-a` and `site-b`. Because no two sites ever race on the same `seat:N` key, `double` drops to `0` and exactly 40 `booked:*` keys exist across the system.

## Common traps

- **Sending all holds to site A.** That stops double bookings, but turns site B into a passive standby for locks and fails the check requiring holds to be distributed across both sites. Partitioning by seat id spreads both load and local-latency wins across both regions.
- **Using a non-deterministic split (like random choice or round-robin per thread).** Both offices must agree on the exact same home site for seat `N` without talking to each other; a pure function of `seat` (such as `seat % 2`) guarantees both offices route `seat:N` to the same Redis.
- **Assuming CRDTs make locks safe.** CRDTs guarantee eventual convergence without losing updates, not linearizable mutual exclusion. Even on a CRDT-backed active-active database, a `SET NX` lock still needs a single home site (or an external consensus store) to prevent double grants during the replication window.

