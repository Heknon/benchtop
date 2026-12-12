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
    explanation: "Redlock needs a majority (3 of 5) and then counts the lock as valid for the TTL minus the time the round took, minus a small drift allowance: 10 − 4.2 ≈ 5.8 s here. If that came out at zero or below, or fewer than three nodes agreed, the client would release on every node and try again later. The clock started before the first `SET`, because the first node's key began expiring the moment it was set."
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
    explanation: "The store remembers the highest token it has accepted for each seat (34) and refuses anything lower, so worker 1's write is rejected however long it was paused. Asking Redis whether the lock is still held, by value or by existence, is a check followed by a write: the pause can fall between the two, and worker 1 is back to writing without the lock. Accepting every write is the double booking the lock was meant to prevent."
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
    explanation: "`release()` runs a Lua script that deletes the key only if it still holds this lock's random token; otherwise the script returns 0 and redis-py raises `LockNotOwnedError` (`Lock.do_release`). That protects the second worker's lock, and tells the first worker, too late, that it ran without the lock for part of its job. Whatever it wrote in that time needs a fencing check at the store."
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
    explanation: "The store needs numbers that only ever grow with each new holder. `INCR` is atomic on one primary, so every grant gets a larger number than the one before. Random tokens have no order, wall clocks differ between machines and can step backwards, and a TTL says nothing about who came later. One caveat: after a failover, the new primary may not have the last few increments (replication is asynchronous), so a token can repeat. Redlock has no single counter at all across its independent primaries, which is the core of Martin Kleppmann's criticism."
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
    explanation: "Redis stores an expiry as an absolute Unix time from the node's own clock. If an administrator or NTP steps that clock forward, the key expires early on that node; with one other node failing or slow, a second client can then get a majority. A constant offset, a time zone or a client running behind changes nothing, because each node only measures the TTL against its own clock and the client only measures its own elapsed time. Redis's author answered that clocks must be slewed, never stepped; critics answer that a safety property should not depend on operators getting that right."
hints:
- "For each question, separate what the lock guarantees while every process runs normally from what it can guarantee about a process that has stopped."
- "Look at `Lock.do_release` in redis-py: what the script compares before it deletes."
---

A lock in Redis is a key with a TTL: `SET lock:seat:12 <token> NX PX 5000`. On one primary,
a failover can lose the key (replication is asynchronous), and two clients can then take the
lock. **Redlock**, proposed by Redis's author, takes the same lock on several independent
primaries (usually five, not replicas of each other) and counts it as held only when a
majority granted it:

1. read the current time;
2. send `SET key token NX PX ttl` to every primary, with a short timeout for each;
3. if a majority answered `OK`, the lock is valid for the TTL minus the time those steps
   took, minus an allowance for clock drift;
4. otherwise, or if no validity is left, delete the key on every primary and retry later.

Redlock is not in redis-py; libraries such as `pottery` implement it. redis-py's `Lock` is
the single-instance version: `SET NX PX` with a random token, released by a script that
deletes the key only if the token still matches.

The debate is about what any lease-based lock can promise. Martin Kleppmann argued that a
lock with a TTL cannot be safe on its own: a process can stop (a garbage-collection pause, a
swapped-out VM, a slow disk) for longer than the TTL and resume believing it still holds
the lock. His remedy is a **fencing token**: a number that grows with every grant, which
the holder sends with each write to the resource it protects (a database, a file store),
so the resource can tell an older holder's write from a newer one. He also pointed out that Redlock's
safety depends on clocks behaving: bounded drift, no jumps. Redis's author answered that
with sensible operations (slewed clocks, a validity check after acquiring) Redlock is safe
for the cases it targets, and that the token problem applies to every lock service.

Both sides agree on the practical part: if a double holder would corrupt data, the
resource must check something the lock issued. A lock without that is an efficiency
measure (it saves duplicate work most of the time), not a correctness guarantee.

Answer from the mechanisms above. Some questions describe one Redis primary, some
Redlock's five.
