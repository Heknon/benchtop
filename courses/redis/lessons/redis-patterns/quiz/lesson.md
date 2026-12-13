---
title: Picking the right tool
summary: Transactions, scripts, WATCH, locks and cache-aside each guarantee something different. Choose between them for five situations.
kind: quiz
minutes: 5
stage: judgment
concepts: [multi-exec, lua-scripts, distributed-locks, cache-aside]
assumes: [nothing]
sources:
- "target/redis-py/redis/lock.py#Lock"
- "target/redis/src/multi.c#execCommand"
- "docs/evidence/atomicity.py"
quiz:
  questions:
  - id: exec-error
    prompt: |
      A checkout sends this transaction. At EXEC time, the HSET fails with
      `WRONGTYPE`, because `order:91` was created as a string by an old release.

      ```text
      MULTI
      DECRBY stock:gig-7 2
      INCRBY sold:gig-7 2
      HSET order:91 status paid
      EXEC
      ```

      What does Redis hold afterwards?
    options:
    - {id: rolled-back, label: "Nothing changed: the failed HSET made Redis undo the DECRBY and the INCRBY"}
    - {id: applied, label: "Stock and sold changed; `order:91` is unchanged, and EXEC's reply holds the error"}
    - {id: refused, label: "Nothing ran: Redis checks every queued command's key types before running any"}
    - {id: stopped, label: "Stock changed and sold didn't: EXEC stops at the first command that fails"}
    answer: applied
    explanation: "EXEC runs every queued command, one after another with no other client in between, and has no rollback. A command that fails while running returns an error in its slot of the reply; the others keep their effects. Only errors found while queueing (an unknown command, a wrong number of arguments) discard the whole transaction. Validate inputs and key types before MULTI, or do the check inside a Lua script."
  - id: hot-stock
    prompt: |
      Stock for a headline gig is decremented by many app servers at once, about
      2,000 times a second at the on-sale, and must never go below zero. Which
      approach keeps it correct with the least work per purchase under that
      contention?
    options:
    - {id: multi, label: "MULTI with GET and DECRBY queued inside, checking the GET's result after EXEC"}
    - {id: lua, label: "A short Lua script that reads the stock and decrements it only if enough is left"}
    - {id: watch, label: "WATCH the stock key, GET it, then MULTI/DECRBY/EXEC, retrying on WatchError"}
    - {id: lock, label: "SET NX PX a lock key, GET and SET the stock, then release with a token check"}
    answer: lua
    explanation: "A script reads and writes in one command, one round trip, with nothing interleaved, so it is correct and never retried. WATCH is also correct, but under heavy contention most EXECs abort and are retried, multiplying the round trips. A lock costs at least three round trips per purchase and brings expiry problems. Inside MULTI the GET returns only QUEUED, so no decision can be made before the DECRBY runs."
  - id: slow-job
    prompt: |
      A nightly job takes `lock:report` with `SET lock:report <random token> NX PX 30000`
      and releases it with a script that deletes the key only if it still holds its
      token. One night the job takes 45 seconds. A second instance starts at 31 s.
      What happens?
    options:
    - {id: blocked, label: "The second instance's SET NX fails until the first job releases at 45 s"}
    - {id: extended, label: "Redis keeps the lock alive while the first job's connection stays open"}
    - {id: overlap, label: "Both jobs run from 31 s; the first job's release at 45 s deletes nothing"}
    - {id: both-fail, label: "Both jobs fail: the first one's next command is refused for holding no lock"}
    answer: overlap
    explanation: "The TTL expired at 30 s and nothing told the first job. The second instance's SET NX succeeds, and both run at once. The token check makes the first job's late release harmless to the second's lock, which is all it can do; it cannot stop the overlap. Redis never ties a key's TTL to a connection. Fencing tokens checked by whatever the job writes to, or extending the lock while working (redis-py's `extend()`), address the overlap."
  - id: stale-page
    prompt: |
      Event pages are cached with cache-aside and a 10-minute TTL. When a price
      changes, the code updates the database and then deletes the page's cache key.
      Under a heavy on-sale, a customer reports the old price five minutes after an
      update. Which explanation fits?
    options:
    - {id: async-del, label: "DEL is applied in the background, so the old page stayed readable for a while"}
    - {id: refill, label: "A reader that fetched the old row before the update stored it after the delete"}
    - {id: ttl-reset, label: "Each read of the cached page reset its TTL, so it never got to expire"}
    - {id: lru, label: "The deleted key was kept by the LRU eviction policy because it was read often"}
    answer: refill
    explanation: "A reader that misses, queries the database just before the update and writes its result after the DEL puts the old row back for the whole TTL. Slow queries during an on-sale widen that window. DEL removes the key immediately (UNLINK frees memory later, but the key is gone at once), GET doesn't touch a key's TTL, and eviction never brings back a deleted key. Versioned fills, leases or a delayed second delete close the window."
  - id: fencing
    prompt: |
      Two worker services update the same order row in Postgres and coordinate with
      a Redis lock (SET NX PX with a random token, compare-and-delete release). A
      worker sometimes pauses longer than the lock's TTL. What makes a paused
      worker's late write harmless?
    options:
    - {id: redlock, label: "Taking the lock with Redlock on five independent Redis primaries instead of one"}
    - {id: watchdog, label: "A background thread in each worker that extends the lock's TTL every few seconds"}
    - {id: fence, label: "An INCR'd number from each lock grant, stored on the row and checked by the UPDATE"}
    - {id: release, label: "Releasing with a script that deletes the lock only if it still holds the token"}
    answer: fence
    explanation: "Only the resource can refuse a stale holder, so the write must carry something the resource checks: a fencing token that grows with every grant (`UPDATE ... WHERE fence <= :fence`). Redlock survives a Redis node failing, not a paused holder. A watchdog thread is paused along with the worker: a stop-the-world pause (GC, a frozen VM) stops every thread in the process. The token-checked release protects the next holder's lock, not the data."
---

Across this track you worked with five distinct coordination and caching tools in Redis:

- **Cache-aside** (with TTLs, jitter, single-flight rebuilds, and versioned invalidation)
- **`MULTI`/`EXEC`** transactions for isolated multi-key batches
- **`WATCH`** optimistic check-and-set with client-side retries
- **Lua scripts and Redis Functions** for atomic read-decide-write logic on the server
- **Distributed locks** (`SET NX PX`, owner tokens, atomic release, and storage-layer fencing)

Each tool makes a narrow, specific promise—and fails in a predictable way if you stretch it past that promise. For each scenario below, trace what happens at the exact moment something goes wrong: a runtime error inside a batch, heavy contention on one key, a worker pausing past a TTL, or a slow reader finishing after a delete.
