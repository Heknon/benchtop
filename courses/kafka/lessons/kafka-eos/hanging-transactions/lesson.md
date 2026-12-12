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

The dashboard consumer reads `orders` with read_committed. It has shown
nothing new for twenty minutes, its lag keeps growing, and every producer of
`orders` looks healthy. The cause is a transaction that a batch job opened and
never finished: the job's pod was killed, and the transaction is still open.

## Why one open transaction stops everyone

A read_committed consumer reads only up to the **last stable offset** (LSO):
the first offset that is part of a still-open transaction. Records after it
wait, even if they were written outside any transaction, because the consumer
cannot know yet whether the open transaction's records will commit or abort.

```text
offset:  0 ......... 19 | 20 ... 24 | 25 ......... 34
         plain records  | open txn  | plain records
                        ^ LSO: read_committed stops here
```

The broker aborts an open transaction once it is older than its producer's
`transaction.timeout.ms` (60 s by default in Java, and up to the broker's
`transaction.max.timeout.ms`, 15 minutes by default). A producer that asked for
a long timeout and died holds the partition back for all of it. If the
producer comes back with the same `transactional.id`, `init_transactions()`
aborts the transaction at once; here it will not come back.

## Finding and aborting it

`kafka-transactions.sh` works per partition:

```text
describe-producers --topic T --partition P   producers that wrote to it
find-hanging --broker-id B                   open transactions older than a limit
abort --topic T --partition P --start-offset N
```

`describe-producers` prints one row per producer. A producer in an open
transaction has a number in `CurrentTransactionStartOffset`; that is the
offset `abort` needs. `abort` writes an abort marker for that producer into
the partition, so the transaction's records are dropped by read_committed
readers and the LSO moves on.

Aborting is not free: whatever the batch job wrote in that transaction is
discarded. The job has to run again.

## Common traps

- **Restarting the consumer.** It resumes at the same LSO and stops again.
- **Waiting it out.** With a long `transaction.timeout.ms` that is up to 15
  minutes of stalled consumers per partition.
- **Looking at `kafka-consumer-groups.sh` lag only.** It measures to the log
  end, so it shows the stall but not its cause.

## Try it

Your script runs with the Kafka CLI on `PATH`, `client.properties` for your
run's user, and `$TOPIC_ORDERS`. Find the producer with an open transaction on
partition 0 of `orders`, abort that transaction, and print a JSON line with
its `producer_id` and `start_offset`.

### What to look for

`describe-producers` shows one row with a start offset; after `abort`,
running it again shows `None` in that column.
