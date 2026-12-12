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

A payment service writes payments in transactions. One batch of ten failed
validation after it was sent, and the service aborted the transaction. The
ledger consumer applied all ten anyway, 5,045 in made-up money. Nothing was
wrong with the producer: the records of an aborted transaction stay in the
log, and this consumer was told to read them.

## What is in the log

```text
offset: 0 ....... 29 30  31 ..... 40 41  42 43 ...... 62 63
        p-0 .. p-29  C  p-100..p-109  A  p-200 .. p-219  C
                     ^ commit marker  ^ abort marker
```

A transaction's records are written as they are produced. When it ends, the
broker appends a **control record** (a commit or abort marker) to each
partition it touched; control records take an offset but are never returned
to your code. Only the consumer decides what to do with the records before a
marker.

## isolation.level

`isolation.level` has two values:

- `read_uncommitted` returns every record, "even transactional messages which
  have been aborted". It is the Java client's default (`DEFAULT_ISOLATION_LEVEL`).
- `read_committed` returns records of committed transactions, and
  non-transactional records, and drops aborted ones. It also stops at the
  **last stable offset**: nothing after the first still-open transaction is
  returned until that transaction ends.

librdkafka, and so the Python client, defaults to `read_committed`, the
opposite of Java. Configs copied between the two keep the explicit
`read_uncommitted` and with it the bug.

## Common traps

- **Thinking abort deletes records.** They stay on disk until retention removes
  them; only readers decide to skip them.
- **Measuring lag with read_committed on and an open transaction.** The
  consumer cannot pass the last stable offset, so lag grows until the
  transaction ends or times out.
- **Expecting dense offsets.** Markers use offsets too: a committed batch of
  30 ends at offset 29 and the next record is at 31.

## Try it

The ledger consumer was configured from a Java service's properties. Fix it so
that the ten aborted payments, p-100 to p-109, never reach the ledger, while
the 50 committed ones do.

### What to look for

The `offset` column in the sink jumps from 29 to 42: offsets 30 to 41 are the
commit marker, the aborted batch and its abort marker.
