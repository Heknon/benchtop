---
title: Two clients, two partitions
summary: Make a Python producer put each key on the same partition as the Java service writing to the same topic.
kind: code
stage: failure
minutes: 8
concepts: [keys-partitioning]
assumes: [Keys choose partitions]
sources:
  - docs/evidence/partitioner_mismatch.py
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/utils/Utils.java#murmur2
kafka:
  topics:
    - name: order-events
      partitions: 12
      seed: {file: _created.jsonl}
runtime:
  timeout: 45
hints:
  - In the run's panel, find `order-1000`'s `created` event and its `paid` event. Are they on the same partition?
  - Both clients hash the key bytes, but not with the same function. `docs/evidence/partitioner_mismatch.py` names both.
  - librdkafka has a setting that chooses the partitioner; one of its values matches the Java client.
checks:
  - id: paid
    type: records
    title: "40 `paid` events are on `order-events`"
    topic: order-events
    where: {type: paid}
    count: 40
    unique: order
    pass: "`order-events` holds a `paid` event for each of the 40 orders."
  - id: java-placement
    type: records
    title: Each key is on the partition the Java client would choose
    topic: order-events
    where: {type: paid}
    partitioner: murmur2
    pass: "All 40 `paid` events are on the partition the Java client's murmur2 gives their key."
    hint: The `created` events show where the Java service puts each key.
  - id: together
    type: records
    title: Each order's events share one partition
    topic: order-events
    one_partition_per_key: true
    pass: "For all 40 orders, `created` and `paid` are on the same partition."
    hint: If the partitioner already matches, compare the key bytes of a `created` and a `paid` event.
---

The order service, written in Java, publishes `created` events to
`order-events`, keyed by order id. A new payments service in Python
publishes `paid` events to the same topic, with the same keys. The
fulfilment consumer handles each order's events in order, which works only
if they share a partition. They do not: most orders now have their events
on two partitions, and `paid` is sometimes processed before `created`.

Both clients pick a partition by hashing the key bytes, but by default with
different functions:

| Client | Default partitioner | Hash |
|---|---|---|
| Java (`BuiltInPartitioner`) | murmur2 | `Utils.murmur2` |
| librdkafka / confluent-kafka | `consistent_random` | CRC32 |

On a 12-partition topic, 465 of 500 keys land on a different partition
(`docs/evidence/partitioner_mismatch.py`). librdkafka's `partitioner`
setting chooses the function; `murmur2_random` matches the Java client (and,
like Java, spreads records without a key):

```python
producer = Producer(kafkalab.client_config(partitioner="murmur2_random"))
```

The partition also depends on the exact key bytes. `order-1000` and
`"order-1000"` (with quotes, from `json.dumps`) hash differently.

## Common traps

- **Assuming one hash.** Every client library chooses its own default; check
  each one that writes to a shared topic.
- **Different key bytes.** Serialising the key differently (JSON, a number
  as text versus as bytes, a schema registry prefix) moves keys as surely as
  a different hash.
- **Fixing it after the fact.** Switching the partitioner on a live topic
  moves keys from then on; events already written stay where they are.

## Try it

`order-events` already holds the Java service's 40 `created` events. Make the
payments producer put each `paid` event on the same partition as that
order's `created` event.

### What to look for

The checks compare each `paid` event's partition with the Java client's
choice for its key, and look for any order spread over two partitions.
