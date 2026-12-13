---
title: Reading only committed data
summary: Make a consumer skip the records of aborted transactions with isolation.level=read_committed, and know what that setting costs.
kind: code
stage: failure
minutes: 7
concepts: [read-committed]
assumes: [The transactional producer]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#ISOLATION_LEVEL_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#DEFAULT_ISOLATION_LEVEL
kafka:
  topics:
    - name: payments
      partitions: 1
      seed:
        - {count: 30, key: "p-{i}", value: {payment_id: "p-{i}", amount: "{10 + i}"}, transaction: commit}
        - {count: 10, key: "p-{100 + i}", value: {payment_id: "p-{100 + i}", amount: "{500 + i}"}, transaction: abort}
        - {count: 20, key: "p-{200 + i}", value: {payment_id: "p-{200 + i}", amount: "{40 + i}"}, transaction: commit}
  groups: [ledger]
runtime:
  timeout: 40
hints:
  - "All 60 records are on the partition. Ten of them belong to a transaction that was aborted. Which consumer setting decides whether you get them?"
checks:
  - id: no-aborted
    type: sink
    title: None of the 10 aborted payments reached the ledger
    where: {payment_id: "~^p-1\\d\\d$"}
    count: 0
    pass: None of the 10 aborted payments (p-100 to p-109) was applied.
  - id: committed
    type: compare
    title: Every committed payment reached the ledger
    topic: payments
    isolation: read_committed
    field: payment_id
    sink: true
    pass: The ledger holds exactly the 50 committed payments.
  - id: once
    type: sink
    title: Each payment was applied once
    count: 50
    unique: payment_id
---

A payment service wraps every batch of payments in a Kafka transaction. One
batch of 10 payments fails validation partway through, and the producer cleanly
aborts the transaction. Everything on the producer side worked as designed—yet
the downstream ledger still credits \$5,045 of phantom money to customer
accounts.

Nothing went wrong on the broker. In Kafka, aborting a transaction does not
erase its records from disk. It is up to each consumer to decide whether to
respect transaction boundaries.

## What is actually stored in the partition log

Because Kafka logs are append-only, a transactional producer's records are
written straight to the partition as they arrive. When the transaction ends,
the broker appends a small **control record** (a commit or abort marker) to
every partition the transaction touched:

```text
offset: 0 .... 29  30  31 ..... 40  41  42 ..... 61  62
        p-0..p-29 [C]  p-100..p-109 [A] p-200..p-219 [C]
                   ^                ^
             commit marker    abort marker
```

Notice two crucial details about control records:
- **They occupy real offsets** (here, offsets `30`, `41`, and `62`), so data
  offsets are no longer contiguous across transaction boundaries.
- **They are never delivered to your application code.** The consumer client
  uses them internally to decide which batches to expose and which to discard.

## How `isolation.level` controls what you see

Every consumer configures `isolation.level` (or `isolation_level` in Python) to
one of two modes:

- **`read_uncommitted`**: returns every data record in the log in offset order,
  including records from open transactions and transactions that were later
  aborted.
- **`read_committed`**: returns non-transactional records and records from
  committed transactions, while silently dropping aborted batches. To preserve
  offset order, it also stops at the **Last Stable Offset (LSO)**—the first
  offset belonging to a still-open transaction—and waits until that transaction
  either commits or aborts.

> [!WARNING]
> Client libraries disagree on the default. The official Java client defaults
> to `read_uncommitted`, whereas `librdkafka` (and therefore Python's
> `confluent-kafka`) defaults to `read_committed`. Teams migrating configs from
> Java often copy `isolation.level=read_uncommitted` verbatim and accidentally
> disable transaction filtering.

## Common traps

- **Assuming `abort_transaction()` deletes records.** Aborted bytes remain in
  the log until normal topic retention or compaction removes them; only
  `read_committed` consumers filter them out.
- **Expecting contiguous offsets.** Because every commit and abort marker takes
  an offset, jumping from offset 29 to offset 42 does not mean records were
  lost—it means markers and aborted records sat in between.
- **Misdiagnosing lag under `read_committed`.** If a producer leaves a
  transaction open, `read_committed` consumers stall at the LSO even while new
  records keep landing at the end of the log, making lag climb until the
  transaction finishes or times out.

## Try it

The `payments` topic has 30 committed payments (`p-0` to `p-29`), 10 aborted
payments (`p-100` to `p-109`), and 20 more committed payments (`p-200` to
`p-219`). The starter consumer was ported from a Java service and still sets
`isolation_level="read_uncommitted"`.

Update the consumer configuration so that only committed payments reach the
ledger.

### What to look for

The sink should end up with exactly 50 rows—none of `p-100` through `p-109`—and
its `offset` column should jump straight from `29` to `42`, skipping the commit
marker (`30`), the 10 aborted payments (`31`–`40`), and the abort marker
(`41`).

