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
  - id: complete
    type: compare
    title: Every event id on the topic is in the sink
    topic: payments
    field: event_id
    sink: true
  - id: crashed
    type: sink
    title: The program was killed and applied payments on both starts
    attempts: 2
---

The ledger consumer commits every 100 records. One night it is killed between
two commits and replays 80 payments: 80 accounts are credited twice. The
next week the payment gateway's producer retries after a timeout, and an event
that had been written already is written again. Both are normal. At-least-once
delivery means the same event can reach you more than once, and the only place
to absorb it is the side effect.

## Where duplicates come from

```text
commit at 300        crash at 379       restart reads from 300
     |------ applied 300..378 ------X
     |------ applied again 300..378 ------>  duplicates
```

Committing after every record narrows the window but does not close it: the
crash can still fall between the side effect and the commit. And a duplicate
written by the producer has its own offset, so no commit strategy skips it.

## Make the write idempotent

An operation is **idempotent** if doing it twice has the same effect as doing
it once. For a database that usually means a unique key on the event id and an
insert that ignores conflicts:

```sql
INSERT INTO payments (event_id, account, amount) VALUES (?, ?, ?)
ON CONFLICT (event_id) DO NOTHING
```

The lab's sink is not a SQL table: `kafkalab.sink(row)` always appends, and
`kafkalab.sink_rows()` returns what is stored. So the program plays the part
of the unique key itself: it loads the stored event ids when it starts and
skips any event it already has.

```python
stored = {row["event_id"] for row in kafkalab.sink_rows()}

def store(event):
    if event["event_id"] in stored:
        return False
    kafkalab.sink({"event_id": event["event_id"], ...})
    stored.add(event["event_id"])
    return True
```

The id must come from the event, assigned once by whoever created it. A key
made up by the consumer, such as the offset or a timestamp, differs for the
producer's duplicate.

## Common traps

- **Remembering ids only in memory.** The set is empty after the restart,
  which is exactly when the replay arrives.
- **Deduplicating on the offset.** A producer retry is a new record with a new
  offset.
- **An increment instead of a set.** `balance = balance + 10` is not
  idempotent; record the payment by id and derive the balance from the rows.

## Try it

The starter stores every event it reads, commits every 100 records, and is
killed after 4 seconds. Make `store()` a no-op for an event id the sink already
holds, so that after the restart the sink holds each of the 550 payments once.

### What to look for

After the restart the program prints how many events it started with, and at
the end how many it skipped: the replay after the crash plus the 50
duplicates.
