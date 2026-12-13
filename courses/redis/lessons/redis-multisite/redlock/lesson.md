---
title: Redlock and its critics
summary: How Redlock takes a lock on a majority of independent Redis primaries, what its safety rests on, and why fencing tokens matter more than the number of nodes.
kind: quiz
minutes: 7
stage: judgment
concepts: [redlock, fencing-tokens]
assumes: [When the lock expires mid-work]
sources:
- "target/redis-py/redis/lock.py#Lock"
- "target/redis-py/redis/lock.py#Lock.do_release"
- "docs/evidence/atomicity.py"
quiz:
  questions:
  - id: validity
    prompt: |
      A client runs Redlock against five independent Redis primaries with a
      10-second lock TTL. It sends `SET lock:seat:12 <token> NX PX 10000` to
      each in turn. Three answer `OK`, two time out, and the whole round took
      4.2 seconds by the client's clock. What does Redlock say the client
      now holds?
    options:
    - {id: full, label: "The lock for 10 s, counted from the last `OK` it received"}
    - {id: none, label: "No lock: every node must agree, so it releases and retries"}
    - {id: three, label: "The lock for 10 s, but only on the three nodes that agreed"}
    - {id: rest, label: "The lock for about 5.8 s, less an allowance for clock drift"}
    answer: rest
    explanation: "Redlock requires a majority quorum (3 of 5) and computes the remaining validity window as `TTL - elapsed - clock_drift` (`10 - 4.2 ≈ 5.8 s`, minus drift). The timer starts *before* the first `SET` because the first node began counting down its TTL immediately. If fewer than 3 nodes agree, or if remaining validity is zero or negative, the client must release the lock on all nodes and back off before retrying."
  - id: fence
    prompt: |
      Seat bookings now carry a fencing token. Worker 1 took the lock for
      seat 12 with token 33, then stopped for 7 seconds in a
      garbage-collection pause, longer than the lock's TTL. Worker 2 took the
      lock with token 34 and booked the seat. Worker 1 resumes and sends its
      booking with token 33. Which rule should the booking store apply?
    options:
    - {id: highest, label: "Accept a write only if its token is at least the highest accepted for the seat"}
    - {id: current, label: "Accept a write only if its token equals the lock key's current value in Redis"}
    - {id: exists, label: "Accept a write only while the seat's lock key still exists in Redis"}
    - {id: latest, label: "Accept every write; the later write replaces the earlier booking"}
    answer: highest
    explanation: "The booking store tracks the highest fencing token it has accepted for each seat (34) and rejects any write carrying a lower token (33), no matter how long Worker 1 paused. Checking Redis before writing — whether by token equality or key existence — creates a check-then-act race: Worker 1 can pause *between* the check and the write, then still overwrite Worker 2's booking. Accepting every write silently causes the exact double booking the lock was meant to stop."
  - id: release
    prompt: |
      On a single Redis, a worker uses redis-py's `Lock(r, "lock:seat:12",
      timeout=5)`. Its job takes 8 seconds; in between, another worker
      acquired the same lock. What happens when the first worker calls
      `release()`?
    options:
    - {id: deletes, label: "It deletes the key, so the second worker loses the lock unnoticed"}
    - {id: silent, label: "It returns quietly and leaves the second worker's key alone"}
    - {id: raises, label: "It raises `LockNotOwnedError` and leaves the second worker's key alone"}
    - {id: blocks, label: "It waits until the second worker releases, then deletes the key"}
    answer: raises
    explanation: "`Lock.do_release` executes a Lua compare-and-delete script that deletes the key only if its stored value still matches this lock's random token. Because the second worker now owns the key with a different token, the script returns `0` and `redis-py` raises `LockNotOwnedError`. That prevents the first worker from deleting someone else's lock — and warns it (after the fact) that its work overlapped with another holder."
  - id: token
    prompt: |
      The team adds fencing tokens to seat locks on a single Redis primary.
      Which value can serve as the token the booking store compares?
    options:
    - {id: uuid, label: "The random value redis-py's `Lock` stores as the lock key's value"}
    - {id: clock, label: "The worker's wall-clock time in milliseconds when it got the lock"}
    - {id: pttl, label: "The lock key's remaining TTL (`PTTL`) read right after taking it"}
    - {id: incr, label: "`INCR fence:seat:12` on the same primary, called after taking the lock"}
    answer: incr
    explanation: "A fencing token must be strictly monotonic across grants so the store can tell newer holders from older ones. `INCR` on a single primary is atomic and strictly increasing. Random UUIDs have no ordering, client wall clocks drift and can jump backwards across machines, and `PTTL` only reflects remaining lease time. Note the failover caveat: asynchronous replication can lose the latest `INCR` values on failover, and Redlock's independent primaries have no shared monotonic counter at all — a central point in Martin Kleppmann's critique."
  - id: clocks
    prompt: |
      Redlock's argument for safety assumes something about time on the Redis
      nodes. With no process pauses and no network delays, which event can
      still let two clients hold the same lock?
    options:
    - {id: jump, label: "One node's system clock is stepped forward, and it expires the key early"}
    - {id: offset, label: "Two nodes' clocks have differed by a constant 30 seconds for a year"}
    - {id: zones, label: "The client and the Redis nodes are configured with different time zones"}
    - {id: behind, label: "The client's clock runs 2 seconds behind every Redis node's clock"}
    answer: jump
    explanation: "Redis stores key expirations as absolute timestamps checked against each node's local clock. If NTP or an operator steps a node's clock forward, the lock key expires prematurely on that node; combined with one unreachable or slow node, a second client can assemble a majority while the first still believes its lease is valid. Constant clock offsets, time-zone differences, or a client running behind do not break Redlock because each node only measures elapsed TTL against its own clock. Salvatore Sanfilippo argued clocks should be slewed rather than stepped; Kleppmann argued safety should not depend on that operational guarantee."
hints:
- "For each question, separate what a lease guarantees while every process runs on time from what happens after a pause or clock jump."
- "Remember how `redis-py`'s `Lock` releases a key: it verifies ownership in a Lua script before deleting."
---

A single-node Redis lock is simple: `SET lock:seat:12 <random-token> NX PX 5000`, paired with a Lua compare-and-delete script on release so an expired holder cannot delete another worker's lock. (`redis-py`'s `Lock` implements this single-instance pattern.)

The weakness of a single primary is **asynchronous failover**. If the primary grants `lock:seat:12` and crashes before that key replicates to its replica, the promoted replica has no record of the lock — and happily grants it to a second worker.

## How Redlock tries to remove the single point of failure

**Redlock**, proposed by Redis's creator Salvatore Sanfilippo, replaces one replicated primary with `N` **independent** Redis primaries (usually five, with no replication between them) and treats a lock as held only when a majority grants it:

1. Record the current local time before sending any command.
2. Attempt `SET key token NX PX ttl` on all `N` primaries in turn, using a short per-node timeout so a dead node does not stall the whole round.
3. If a majority (`>= 3` of `5`) replied `OK`, compute the remaining validity time by subtracting the total elapsed acquisition time and a small clock-drift margin from the TTL.
4. If fewer than a majority agreed — or if no validity time remains — release the key on every node and retry after a random delay.

(`redis-py` does not bundle Redlock; third-party libraries such as `pottery` implement it.)

## The Kleppmann vs Sanfilippo debate

Redlock sparked one of distributed systems' most instructive debates, between Martin Kleppmann and Salvatore Sanfilippo, over what *any* lease-based lock can promise.

Two failure modes sit at the center of the argument:

- **Process pauses outlast every TTL.** Even if the lock service itself is flawless, a worker holding a lock can freeze for seconds during a garbage-collection pause, a swapped-out VM, or a stalled disk. While it is frozen, its lease expires and a second worker acquires the lock. When the first worker wakes up, it still believes it holds the lock and sends a stale write to the downstream store.
- **Timing and clock assumptions.** Redlock's safety depends on bounded clock drift and on system clocks advancing smoothly rather than jumping. Sanfilippo argued that in properly operated clusters (slewed NTP, post-acquisition validity checks), Redlock is safe for its intended use. Kleppmann argued that a distributed algorithm's safety should not fail silently if an operator or NTP daemon steps a clock forward.

## Fencing tokens: moving safety to the resource

Kleppmann's remedy is a **fencing token** — a strictly increasing number issued with every lock grant and sent along with every write to the protected resource (a database, ledger, or file store):

```text
Worker 1             Lock service            Protected store
  |-- acquire --------->|                         |
  |<-- lock (tok 10) ---|                         |
  |  [GC pause > TTL]   |                         |
  |                     |<-- acquire -- Worker 2  |
  |                     |--- lock (tok 11) ------>|
  |                     |     Worker 2 writes --->|
  |-- write (tok 10) ---------------------------->| rejected
```

Once the protected store enforces token ordering itself, even a worker that wakes up minutes after its lock expired cannot corrupt state.

Both sides agree on the practical takeaway: distinguish **efficiency locks** from **correctness locks**. If holding a lock twice merely wastes CPU (doing the same work twice), a Redis lease is a great fit. If a double holder corrupts data or double-charges a customer, the storage layer itself must validate a monotonic token issued by a consensus-backed lock service — not rely on lease timing alone.

Answer the questions below from these mechanisms. Pay attention to whether each scenario describes a single Redis primary or Redlock's five independent primaries.

