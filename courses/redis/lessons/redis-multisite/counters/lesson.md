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

Two box offices sell tickets for gig 7, one in each site, and both count sales with
`INCR sold:gig:7` on their local Redis. Each site's counter climbs to 300. After
replication the total in both sites is 300, not 600: half the sales are gone, and no
command failed.

The cause is how the sites replicate. This lab's active-active **simulation** (see **Locks
when both sites accept writes**) copies a written key's whole value to the other site after
the WAN delay. When both sites changed the same key within that window, the copy from the
site that wrote last replaces the other's value. For a counter, that value already
includes only that site's increments:

```text
site A: 300 x INCR        site B: 300 x INCR
  sold:gig:7 = 300          sold:gig:7 = 300
        \                         /
         +-- values cross, 300 ms +
site A: 300 (B's copy)    site B: 300 (A's copy)
```

A counter replicated as a value is a **register**: the last value wins. A counter that
replicates its **increments** instead (each site sends "+1", the other adds it) converges
on the sum. That is what conflict-free replicated data types (CRDTs) do for counters.
Redis Enterprise's Active-Active databases document `INCRBY` on a counter as merged this
way across sites. This lab's sync agent has a `counters: merge` mode that imitates it; this
lesson runs with `counters: lww`, which copies counter values like any other value.

You will meet `lww` behaviour even on a CRDT database: a count kept as a string that the
application reads, adds to and writes back, a JSON document with a counter inside, or a
replication tool that copies keys. The design that survives it uses no merge at all:
**one key per site**. Each site increments only its own key, so no two sites ever write
the same key and last-writer-wins has nothing to decide. The total is the sum of the
keys, read from either site once replication has caught up. This is the classic grow-only
counter (G-counter), built by hand.

| Environment variable | What it is |
|---|---|
| `SITE_A_URL` | site A's Redis; its writes reach site B after 300 ms |
| `SITE_B_URL` | site B's Redis; its writes reach site A after 300 ms |

### The task

`main.py` runs two box offices at once, one per site, each selling 300 tickets. Change the
counter design so that, after replication, both sites hold a total of 600. Each office
still counts on its own site. Print one JSON line with `total_a` and `total_b`: the total
as each site sees it, read after the last increments have crossed the WAN.

## Common traps

- **One key, incremented in both sites.** Each site's value is right locally and wrong
  after replication.
- **One hash with a field per site.** It looks like a key per site, but it is one key: this
  simulation copies the whole hash, so the last copy wins. Redis Enterprise merges hash
  fields individually; a design that depends on that is tied to that product.
- **Reading the total too early.** Right after the last `INCR`, the other site's key has
  not arrived yet; the total is short by whatever is still crossing the WAN.

## Try it

Give each site its own key, sum them for the total, and run.

### What to look for

Both totals should be 600, and `MGET` on either site should show 300 in each site's key.
In **Keys**, both sites hold both keys: each site's key arrived at the other by
replication, and only its home site ever changed it. With the starter's single key, each
site ends with the value of whichever site's copy arrived last. The same per-site idea
works for counts that go down (refunds): each site increments and decrements only its own
key.
