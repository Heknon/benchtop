---
title: An idempotent sink
summary: Make a consumer's side effect safe to repeat by keying it on the event id, so replays after a crash and duplicates from the producer change nothing.
kind: code
stage: happy
minutes: 9
concepts: [idempotent-consumer, delivery-semantics]
assumes: [Commit after processing]
sources:
  - target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi
kafka:
  topics:
    - name: payments
      partitions: 2
      seed:
        count: 600
        key: "acct-{(i if i < 550 else i - 550) % 20}"
        value: {event_id: "pay-{i if i < 550 else i - 550}", account: "acct-{(i if i < 550 else i - 550) % 20}", amount: "{(i if i < 550 else i - 550) % 90 + 10}"}
  groups: [ledger]
runtime:
  timeout: 90
  crash: {after_s: 4}
hints:
  - "Two things replay events here: the crash (everything after the last commit) and the producer (50 events are on the topic twice). Committing more often helps with only one of them."
  - "What tells you an event is one you have already applied? It has to survive the restart."
checks:
  - id: once-each
    type: sink
    title: Each of the 550 payments was applied exactly once
    count: 550
    unique: event_id
    pass: 550 payments applied, each once, across the crash and the 50 duplicates on the topic.
  - id: crashed
    type: sink
    title: The program was killed and applied payments on both starts
    attempts: 2
    pass: Payments were applied on both starts, before and after the kill.
---

A ledger consumer reads `payments`, credits each customer account, and commits
its offsets every 100 records. One night the pod is killed at record 379, right
before its next commit. When it restarts, Kafka hands it everything from offset
300 again—and 79 customers are credited twice. A week later, the payment
gateway times out waiting for a broker acknowledgement and retries a send that
had actually succeeded. Now the same payment sits in the topic twice, at two
different offsets.

Neither incident is a Kafka bug. Under **at-least-once** delivery, duplicates
are a normal part of failure recovery. The only place you can absorb every kind
of duplicate is at the side effect itself.

## Why duplicates happen in two different ways

```text
1) Consumer replay after a crash (same offsets):
   commit 300        crash at 379
        |--- applied 300..378 ---X
        |--- re-reads 300..378 -----> duplicate effects

2) Producer retry after a timeout (different offsets):
   offset 410: pay-12  ──┐ same event_id, two offsets
   offset 562: pay-12  ──┘ (no commit trick skips this)
```

Committing after every single record shrinks the consumer replay window, but it
never closes it: a crash can still land in the gap between writing the ledger
row and committing the offset. And a duplicate produced by an upstream retry
has a brand-new offset, so no consumer commit strategy can ever filter it out.

## Make the write idempotent

An operation is **idempotent** if running it twice produces the exact same
state as running it once. In a relational database, you enforce this with a
unique constraint on the event's own ID and an insert that ignores conflicts:

```sql
INSERT INTO payments (event_id, account, amount)
VALUES (?, ?, ?)
ON CONFLICT (event_id) DO NOTHING
```

Because the lab's sink is an append-only store rather than a SQL table,
`kafkalab.sink(row)` always appends and `kafkalab.sink_rows()` returns every
row stored so far (surviving restarts). Your consumer can play the role of that
unique index itself:

```python
stored = {row["event_id"] for row in kafkalab.sink_rows()}

def store(event):
    if event["event_id"] in stored:
        return False
    kafkalab.sink({"event_id": event["event_id"], ...})
    stored.add(event["event_id"])
    return True
```

Walk through what happens across a crash:

1. **On startup**, the consumer rebuilds `stored` from `kafkalab.sink_rows()`,
   so it remembers every `event_id` written before the crash.
2. **On each record**, `store()` checks `stored` first. If the `event_id` is
   already there, it returns `False` and touches nothing.
3. **On a new event**, it appends the row and adds `event_id` to `stored` so
   any later producer duplicate in the same run is also skipped.

> [!NOTE]
> The deduplication key must be a stable business or event ID assigned once by
> the producer when the event is created. A value invented by the consumer—such
> as the Kafka offset or processing timestamp—will differ on a producer retry
> and let duplicates slip through.

## Common traps

- **Keeping seen IDs only in memory.** Starting with `stored = set()` catches
  duplicates within one run, but the moment the process restarts after a crash,
  the set is empty and every replayed payment is applied a second time.
- **Deduplicating by `(partition, offset)`.** That hides consumer replays, but
  a producer retry writes the same payment at a new offset, so the ledger still
  double-credits the account.
- **Mutating a running total directly.** An update like
  `UPDATE accounts SET balance = balance + 10` is not idempotent on its own.
  Record each payment row keyed by `event_id` (or guard the balance update in
  the same database transaction as an insert into a processed-events table).

## Try it

The starter consumer applies every record it reads, commits every 100 records,
and is killed after 4 seconds. The `payments` topic holds 550 unique payments
plus 50 producer duplicates (600 records total).

Update `store()` so that any `event_id` already present in the sink is a no-op,
and make sure that knowledge survives the restart.

### What to look for

When the restarted consumer finishes, the sink should hold exactly 550 unique
payments, and the printed `skipped` count should reflect both the crash replay
and the 50 producer duplicates.

