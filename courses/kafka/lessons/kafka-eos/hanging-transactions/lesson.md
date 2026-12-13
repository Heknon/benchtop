---
title: A transaction that never ends
summary: Find the open transaction that holds back read_committed consumers with kafka-transactions.sh, and abort it.
kind: task
stage: failure
minutes: 8
concepts: [hanging-transaction, transactions]
assumes: [Reading only committed data]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#TRANSACTION_TIMEOUT_CONFIG
  - target/kafka_2.13-4.3.2/bin/kafka-transactions.sh
kafka:
  topics:
    - name: orders
      partitions: 1
      seed:
        - {count: 20, key: "o-{i}", value: {order_id: "o-{i}"}}
        - {count: 5, key: "o-{20 + i}", value: {order_id: "o-{20 + i}"}, transaction: open}
        - {count: 10, key: "o-{25 + i}", value: {order_id: "o-{25 + i}"}}
runtime:
  timeout: 120
hints:
  - "`kafka-transactions.sh describe-producers --topic ... --partition 0` lists the producers that wrote to the partition. Which column says a transaction is still open, and where it started?"
  - "`kafka-transactions.sh abort` needs the topic, the partition and the transaction's start offset."
checks:
  - id: stable
    type: offsets
    title: No open transaction holds back `orders` any more
    topic: orders
    stable: true
    pass: "The last stable offset of `orders` is back at the log end: read_committed consumers can read everything."
  - id: readable
    type: records
    title: A read_committed reader now sees the 30 committed orders, not the 5 aborted ones
    topic: orders
    isolation: read_committed
    count: 30
  - id: producer
    type: report
    title: The script reported the producer id of the hanging transaction
    fact: seeded
    key: hanging_pid
    field: producer_id
    pass: The producer id the script printed is the one that held the transaction open.
---

Your real-time orders dashboard (`isolation.level=read_committed`) has shown
zero new orders for twenty minutes. Consumer lag is climbing steadily, yet
every checkout producer looks healthy and new orders are landing in the
partition every second. Restarting the dashboard consumer does nothing—it
freezes at the exact same offset.

The culprit is a **hanging transaction**: a one-off batch job opened a
transaction on `orders`, wrote five records, and died before committing or
aborting—and unlike a long-running service, that job is never coming back to
restart.

## Why one open transaction stalls every `read_committed` reader

A `read_committed` consumer must deliver records in strict offset order without
ever exposing uncommitted data. Even when plain (non-transactional) records or
later committed transactions sit further ahead in the partition, the consumer
cannot skip past an undecided transaction—it does not yet know whether those
earlier offsets will commit or abort.

So every `read_committed` reader stops at the **Last Stable Offset (LSO)**: the
first offset belonging to any still-open transaction.

```text
offset: 0 ........ 19 | 20 ... 24 | 25 ........ 34
        plain records | open txn  | plain records
        (readable)    ^ (deciding)  (blocked!)
                      LSO: read_committed stops here
```

Normally, one of two safety nets clears an open transaction:
- **Restarting the producer** with the same `transactional.id` calls
  `init_transactions()`, which aborts the unfinished transaction immediately.
- **Transaction timeout:** the broker aborts an idle transaction once it
  exceeds the producer's `transaction.timeout.ms` (60 seconds by default, up to
  the broker's `transaction.max.timeout.ms`, which defaults to 15 minutes).

When a job requests a long timeout and dies without restarting—or when a
transaction coordinator bug leaves an orphaned marker—every `read_committed`
consumer on that partition is stuck at the LSO until an operator intervenes.

## Finding and aborting a hanging transaction

Kafka ships `kafka-transactions.sh` to inspect and resolve stuck transactions:

```text
describe-producers --topic T --partition P
    List producers with active state on that partition.
find-hanging --broker-id B
    Find open transactions older than a broker threshold.
abort --topic T --partition P --start-offset N
    Force-write an abort marker for the txn at offset N.
```

Start with `describe-producers` on the stalled partition. Its output table
shows one row per producer, including `ProducerId` and
`CurrentTransactionStartOffset`. Any producer currently holding an open
transaction has a numeric offset (instead of `None`) in
`CurrentTransactionStartOffset`.

Passing that offset to `kafka-transactions.sh abort` writes an abort marker for
that producer directly into the partition. The moment the abort marker lands,
`read_committed` consumers drop the five aborted records, the LSO advances to
the end of the log, and the stalled consumers immediately drain the backlog.

> [!WARNING]
> Manually aborting a hanging transaction unblocks downstream consumers right
> away, but it permanently discards the uncommitted records inside that
> transaction. If those records represent real work, the upstream batch job
> must be re-run.

## Common traps

- **Restarting the stalled consumer.** The consumer reconnects, fetches up to
  the exact same LSO, and stalls again. The problem is on the partition, not in
  the consumer process.
- **Checking `kafka-consumer-groups.sh` lag alone.** Consumer-group lag
  compares the committed offset against the log end offset (LEO). It confirms
  that consumers are falling behind, but it will not show you the LSO or the
  open transaction causing the block.
- **Waiting out a long timeout in an outage.** A producer configured with the
  maximum 15-minute `transaction.timeout.ms` freezes every `read_committed`
  consumer on that partition for the full 15 minutes unless aborted manually.

## Try it

Your script runs with `kafka-transactions.sh` on `PATH`, `client.properties`
configured for your user, and `$TOPIC_ORDERS` pointing to the `orders` topic.

1. Use `kafka-transactions.sh describe-producers` on partition `0` of
   `$TOPIC_ORDERS` to find the producer with an open transaction and its
   `CurrentTransactionStartOffset`.
2. Run `kafka-transactions.sh abort` for that topic, partition, and start
   offset.
3. Print a JSON line containing the hanging transaction's `producer_id` and
   `start_offset` (for example: `{"producer_id": 1234, "start_offset": 20}`).

### What to look for

Before `abort`, `describe-producers` shows one row with a numeric
`CurrentTransactionStartOffset`. After `abort`, running `describe-producers`
again shows `None` in that column, and a `read_committed` reader can now read
all 30 non-aborted orders.

