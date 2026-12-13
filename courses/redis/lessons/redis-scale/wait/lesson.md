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

A payment service writes `payment:pay-017 captured` and adds 25 to the merchant's total.
Redis replies `OK`. If the primary dies a moment later, before the write has streamed to its
replica, Sentinel promotes the replica and the payment is gone, although the client was
told `OK`. Replication is asynchronous (**Stale reads from a replica**).

`WAIT numreplicas timeout` narrows that window. It blocks the client until `numreplicas`
replicas have acknowledged every write this connection made so far, or until `timeout`
milliseconds pass, and returns **how many replicas** acknowledged:

```text
SET payment:pay-017 captured   -> OK
INCRBY merchant:total 25       -> 425
WAIT 1 500                     -> 1      a replica has both writes
...
WAIT 1 500                     -> 0      after 500 ms: no replica has them yet
```

What `WAIT` does not do matters as much:

- A reply of 0 does not undo anything. The writes are on the primary, other clients can
  read them, and they will reach the replica once it reconnects, unless the primary dies
  first.
- A reply of 1 is not a durability guarantee either: the replica has the write in memory,
  and a failover can still pick another replica that does not.
- `timeout 0` means wait forever.

So a 0 reply is information: "this payment is on one machine only right now". The service
decides what that means. Here it means flagging the payment for someone to reconcile later.

A primary can also refuse writes outright when it has too few replicas:
`min-replicas-to-write 1` with `min-replicas-max-lag 10` makes it answer
`NOREPLICAS Not enough good replicas to write` when no replica has acknowledged within
10 s. That protects every client at once, at the price of refusing writes; **Split brain**
uses it.

### The task

`main.py` records 60 payments, 100 ms apart. Between about 2 and 4 seconds in, the lab
cuts the replica off from the primary; then the link comes back. After each payment:

- `WAIT` for 1 replica, at most 500 ms;
- if no replica acknowledged, write `review:<pid>` (any value) and count the payment as
  unconfirmed; do not delete or repeat it;
- at the end, print one JSON line with `confirmed` and `unconfirmed`.

## Common traps

- **Treating 0 as a failed write and running the payment again.** The first one is still
  there: the total counts it twice.
- **Deleting the payment on 0.** The card was charged; now nothing records it.
- **`WAIT 1 0`.** With the replica gone, the program blocks until the run is killed.

## Try it

Add the `WAIT` and the check on its reply, and run it.

### What to look for

In **Commands**, filter on `WAIT`: most take a few milliseconds and return 1. A short run
of them in the middle takes 500 ms each and returns 0: the time the replica was cut off and
reconnecting. Those payments, and only those, have a `review:` key.
