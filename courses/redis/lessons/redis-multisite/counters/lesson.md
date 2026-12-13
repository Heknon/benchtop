---
title: Counters across sites
summary: Two box offices count sales on one key in two active sites, and half the sales vanish. Design a counter that last-writer-wins replication cannot lose.
kind: code
minutes: 8
stage: failure
concepts: [crdt-counters]
assumes: [Locks when both sites accept writes]
sources:
- "docs/evidence/multisite.py"
runtime: {timeout: 30}
redis:
  topology: sites
  sites: {mode: active, delay_ms: 300, counters: lww}
checks:
- id: total-a
  type: report
  title: "Site A's total counts every sale in both sites"
  compare:
    total_a: {commands: {cmd: [INCR, INCRBY, HINCRBY], err: none}, tolerance: 0}
  hint: "The sync agent copies a key's whole value to the other site; when both sites changed the same key, the later copy replaces the other site's increments."
- id: total-b
  type: report
  title: "Site B's total counts every sale in both sites"
  compare:
    total_b: {commands: {cmd: [INCR, INCRBY, HINCRBY], err: none}, tolerance: 0}
  hint: "Read the total after the last increments have crossed the WAN, from data both sites hold."
- id: local-a
  type: commands
  title: Box office A counted its 300 sales on site A
  cmd: [INCR, INCRBY, HINCRBY]
  args: ["~^sold:"]
  node: site-a
  err: none
  count: {min: 300}
  hint: "Sending every increment to one site works, at a WAN round trip per sale, and stops counting when the WAN is cut. Here each office counts on its own site."
- id: local-b
  type: commands
  title: Box office B counted its 300 sales on site B
  cmd: [INCR, INCRBY, HINCRBY]
  args: ["~^sold:"]
  node: site-b
  err: none
  count: {min: 300}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Last writer wins per key. A key that only one site ever writes has no conflicts."
- "Give each site its own counter key, for example `sold:gig:7:site-a` and `sold:gig:7:site-b`, and make the total the sum of the two (`MGET` both)."
- "A hash with one field per site is still one key to this simulation: the whole hash is copied, and the last copy wins."
---

Two regional box offices are selling tickets for gig 7 at the same time. Each office runs `INCR sold:gig:7` against its local active-active Redis 300 times. Locally, both counters climb cleanly to 300. Not a single command returns an error. Yet a second later, after replication catches up, both sites report `300` instead of `600`. Half the sales silently vanished.

## Why last-writer-wins clobbers counters

The bug is the difference between replicating a **state value** and replicating an **operation**.

When an active-active replicator copies a key's current value across the WAN, every key behaves as a **last-writer-wins (LWW) register**. Site A increments its local copy to 300; site B increments its local copy to 300. When those full-value copies cross the 300 ms link, each side's value replaces the other's — discarding every increment made on the remote site:

```text
site A: 300 x INCR           site B: 300 x INCR
  sold:gig:7 = 300             sold:gig:7 = 300
        \                            /
         +-- full values cross WAN --+ (300 ms)
site A: 300 (B overwrote A)  site B: 300 (A overwrote B)
```

A counter replicated as **deltas** instead ("site A added +1", "site B added +1") converges on the true sum of 600. That is how conflict-free replicated data types (**CRDTs**) handle counters.

> [!NOTE]
> Open-source Redis has no built-in active-active replication. Redis Enterprise's Active-Active databases document CRDT counters that merge `INCRBY` deltas automatically across regions. This lab does not run Redis Enterprise; its sync-agent simulation supports both a delta-merging mode (`counters: merge`) and a value-copying mode (`counters: lww`). This lesson runs in `counters: lww` so you can see the failure and build a counter that does not depend on engine-specific CRDT merging.

Even if your database supports CRDT counters, you still hit LWW clobbering in production whenever a count lives inside a read-modify-write `SET`, a JSON blob, or a key-copying replication pipeline.

## Building a conflict-free counter by hand

The classic CRDT counter — a **G-counter** (grow-only counter), or a **PN-counter** when decrements are also needed — does not require any special merge logic from the storage engine. Instead, **each site owns its own key**:

- `site-a` only increments `sold:gig:7:site-a`
- `site-b` only increments `sold:gig:7:site-b`

Because no two sites ever write the same key, last-writer-wins never has a conflict to resolve. Both keys replicate across the WAN untouched, and any site can compute the global total by summing all per-site keys in one round trip:

```python
def total(r: redis.Redis) -> int:
    values = r.mget("sold:gig:7:site-a", "sold:gig:7:site-b")
    return sum(int(v or 0) for v in values)
```

If you also need refunds (decrements), the same single-writer rule holds: each site runs `INCRBY` / `DECRBY` only on its own key (or separates positive and negative keys per site), and the global total is still the sum across sites.

| Environment variable | What it is |
|---|---|
| `SITE_A_URL` | Site A's Redis; writes replicate to site B after 300 ms |
| `SITE_B_URL` | Site B's Redis; writes replicate to site A after 300 ms |

## Try it

`main.py` runs two concurrent box offices (`site-a` and `site-b`), each selling 300 tickets (`SALES = 300`) and then waiting 1 second for replication to settle before printing `total_a` and `total_b`.

Update `main.py` so that:

1. Each box office increments its own per-site key locally (still prefixed with `sold:`, on its own site).
2. `total(r)` reads all per-site keys from `r` (for example with `MGET`) and returns their sum.
3. Keep the final JSON line reporting `sales`, `total_a`, and `total_b`.

### What to look for

Both `total_a` and `total_b` should equal `600`, with 300 `INCR` commands recorded on `site-a` and 300 on `site-b`. In **Keys**, both Redis instances should hold both per-site keys (`300` each) — each key was mutated by only one site and replicated cleanly to the other.

## Common traps

- **Incrementing one shared key in both sites.** Locally each site looks accurate while it is writing, then half the increments vanish silently as soon as the remote site's copy arrives.
- **Putting per-site fields inside a single Redis hash.** `HINCRBY sold:gig:7 site-a 1` looks partitioned, but to a key-level LWW replicator the entire hash is one key: copying the whole hash still overwrites the other site's field. (Redis Enterprise merges hash fields individually, but relying on that ties your data model to a specific engine.)
- **Reading the total before replication catches up.** Immediately after the threads finish, the remote site's latest increments are still crossing the 300 ms WAN; reading without waiting shows a temporarily lower sum.

