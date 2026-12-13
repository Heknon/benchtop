---
title: WAIT and what it promises
summary: Wait for a replica after each payment, and handle the reply that says no replica has it, without undoing or repeating the payment.
kind: code
minutes: 8
stage: options
concepts: [wait-command, min-replicas]
assumes: [Stale reads from a replica]
sources:
- "target/redis/src/replication.c#waitCommand"
- "target/redis/redis.conf:823"
- "docs/evidence/replication.py"
runtime: {timeout: 40}
redis:
  topology: replicated
  replicas: 1
  events:
  - {op: isolate, node: primary, at: [1.5, 2.5], note: "the replica loses its link to the primary"}
  - {op: heal, node: primary, at: [4, 4.5], note: "the link is back"}
checks:
- id: waited
  type: commands
  title: "Your program sent WAIT after every payment (60)"
  cmd: WAIT
  count: {min: 60}
  hint: "`r.wait(numreplicas, timeout_ms)` sends `WAIT` and returns how many replicas acknowledged."
- id: bounded
  type: commands
  title: "Every WAIT had a timeout"
  cmd: WAIT
  args: [null, "0"]
  count: {max: 0}
  pass: "No WAIT had timeout 0 (wait forever)."
  fail: "A WAIT was sent with timeout 0, which means wait forever: with the replica cut off, the payment would never complete."
- id: isolated
  type: events
  title: The lab cut the replica off while your program ran
  kind: isolate
  count: 1
- id: kept
  type: keys
  title: "All 60 payments are still recorded"
  pattern: "payment:*"
  count: 60
  hint: "A WAIT reply of 0 does not mean the write failed: the primary has it. Deleting it loses a payment that was captured."
- id: once
  type: value
  title: "The merchant total counts each payment once (60 x 25 = 1500)"
  key: "merchant:total"
  equals: 1500
  hint: "Running the payment again after WAIT returned 0 applies it twice: the first one was never undone."
- id: flagged
  type: keys
  title: "The payments WAIT could not confirm are flagged for review"
  pattern: "review:*"
  count: {min: 1, max: 30}
  hint: "While the replica is cut off (about 2 to 4 s into the run), WAIT returns 0 after its timeout. Those payments, and only those, get a `review:<pid>` key."
- id: report
  type: report
  title: "Your report's `unconfirmed` matches the flagged payments"
  compare:
    unconfirmed: {keys: "review:*", tolerance: 0}
    confirmed: {keys: "review:*", offset: 60, scale: -1, tolerance: 0}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`WAIT 1 500`: block until 1 replica has acknowledged this connection's writes, or 500 ms have passed, and return the number that did."
- "Compare the reply with 1. Below it, the payment is on the primary only: keep it, flag it, move on."
- "Do not wrap the payment in a retry loop on a 0 reply: `INCRBY` would run twice."
---

A payment service writes `payment:pay-017 captured` and adds 25 to `merchant:total`. Redis
replies `OK`. Five milliseconds later, the primary crashes before those bytes reach its
replica. Sentinel promotes the replica, and the payment disappears—even though your
service already told the caller it succeeded.

Because Redis replication is asynchronous (**Stale reads from a replica**), an `OK` from
the primary only means the write is in the primary's memory.

## How WAIT works

Every primary tracks a monotonically increasing byte offset in its replication stream, and
each replica periodically reports its progress back with `REPLCONF ACK <offset>`.

`WAIT numreplicas timeout` pauses **only the calling connection** until at least
`numreplicas` replicas have acknowledged a replication offset covering every write this
connection sent so far, or until `timeout` milliseconds elapse. It returns an integer: the
number of replicas that acknowledged in time.

```text
-- replica connected --
SET payment:pay-017 captured -> OK
INCRBY merchant:total 25     -> 425
WAIT 1 500                   -> 1   (replica has both writes)

-- replica isolated --
SET payment:pay-025 captured -> OK
INCRBY merchant:total 25     -> 625
WAIT 1 500                   -> 0   (500 ms elapsed: 0 acks)
```

In redis-py, `r.wait(numreplicas, timeout)` sends `WAIT` and returns that integer count:

```python
acks = r.wait(1, 500)  # wait up to 500 ms for 1 replica
if acks < 1:
    # Still on the primary only; do not undo or repeat the write.
    r.set(f"review:{pid}", "unconfirmed")
```

## What WAIT does not guarantee

Understanding the limits of `WAIT` prevents serious production bugs:

- **A `0` reply does not roll back the write.** Both `SET` and `INCRBY` already succeeded
  on the primary, other clients can read them, and they will replicate once the link
  heals (unless the primary dies first). A `0` reply is a signal: "right now, this write
  lives on one machine only." Your application decides how to respond—here, by flagging
  the payment for reconciliation.
- **It waits for memory, not disk `fsync`.** `WAIT` confirms that a replica received and
  applied the replication offset in memory, not that it flushed to disk.
- **It is not a consensus commit.** Even after `WAIT` returns `1`, a failover could still
  promote a *different* replica that lacked the write, or both machines could lose power
  simultaneously.
- **`timeout = 0` blocks forever.** If no replica is reachable, `WAIT 1 0` hangs the
  connection indefinitely.

> [!NOTE]
> `WAIT` is per-client and advisory: it tells *one* connection whether its writes reached
> a replica. To make the primary refuse writes server-wide when too few replicas are
> attached, Redis provides `min-replicas-to-write` and `min-replicas-max-lag`, which you
> will use in **Split brain**.

## Common traps

- **Retrying the payment when `WAIT` returns `0`.** The original `SET` and `INCRBY` were
  never undone. Running them again charges `merchant:total` twice.
- **Deleting the payment on `0`.** The card was already captured; deleting the key throws
  away the only record you have.
- **Passing `0` as the timeout (`r.wait(1, 0)`).** When the replica is cut off, the
  connection blocks until the process is killed.

## Try it

`main.py` records 60 payments (`payment:pay-000` through `payment:pay-059`), 100 ms apart,
and adds `25` to `merchant:total` for each one. Roughly 2 seconds into the run, the lab
isolates the replica from the primary, then heals the link around 4 seconds in.

Update `main.py` so that after each payment:

1. Call `r.wait(1, 500)` to wait at most 500 ms for 1 replica to acknowledge.
2. If at least 1 replica acknowledged, increment `confirmed`.
3. If `0` replicas acknowledged, write `review:<pid>` (any value) and increment
   `unconfirmed`—without deleting or repeating the payment.
4. Keep the final JSON line reporting `confirmed` and `unconfirmed`.

### What to look for

In the **Commands** tab, filter on `WAIT`: most calls finish in a few milliseconds and
return `1`. During the partition in the middle of the run, a stretch of `WAIT` calls takes
~500 ms each and returns `0`. Those exact payments—and only those—have a `review:*` key in
the **Keys** tab, while `merchant:total` equals `1500` (`60 * 25`).
