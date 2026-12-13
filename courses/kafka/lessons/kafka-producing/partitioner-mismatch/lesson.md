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
  - Both clients hash the key bytes, but not with the same hash function.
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

An order service written in Java publishes `created` events to `order-events`,
keyed by order ID (`order-1000`). A new Python payments service starts
publishing `paid` events to the same topic, using the exact same order IDs as
keys. The fulfillment consumer relies on per-order ordering, which holds only
when all events for an order share a partition. Instead, fulfillment starts
receiving `paid` before `created`—because for most orders, the two services
are landing the same key on **two different partitions**.

Kafka brokers never choose which partition a keyed record goes to—the
**producer client** does, by hashing the raw key bytes and taking the result
modulo the partition count. Because partitioning happens client-side, each
client library ships with its own default hash algorithm:

| Client | Default partitioner | Hash function |
|---|---|---|
| Java (`BuiltInPartitioner`) | murmur2 | `murmur2(key) % N` |
| librdkafka / `confluent-kafka` | `consistent_random` | `CRC32(key) % N` |

```text
key = b"order-1000" (12 partitions)
  Java default   --> murmur2 % 12 --> partition 4 (created)
  Python default --> CRC32   % 12 --> partition 9 (paid)
```

On a 12-partition topic, over 90% of keys land on a different partition
between those two defaults, silently breaking per-key ordering across services.

To match the Java client from `confluent-kafka`, set librdkafka's
`partitioner` option to `"murmur2_random"`. It uses the exact same `murmur2`
algorithm for keyed records and distributes keyless records randomly across
partitions:

```python
producer = Producer(kafkalab.client_config(partitioner="murmur2_random"))
```

Matching the hash function is only half the story: the **exact key bytes**
must match too. `"order-1000"` encoded as plain UTF-8 (`b"order-1000"`, 10
bytes) hashes differently from `json.dumps("order-1000")` (`b'"order-1000"'`,
12 bytes with quotes).

> [!WARNING]
> Changing a producer's `partitioner` on a live topic only affects *future*
> records. Records already written stay on their old partitions, so switching
> mid-flight temporarily splits active keys across two partitions until old
> records drain.

## Common traps

- **Assuming Kafka enforces one universal key hash.** Partitioning is a
  client-side calculation; every language client (Java, librdkafka, Go, .NET)
  must be checked whenever multiple services write to a shared keyed topic.
- **Mismatched key serialization.** Passing a string in one service and a
  JSON-quoted string, integer bytes, or schema-prefixed key in another changes
  the input bytes and scatters keys across partitions just like a different
  hash.
- **Fixing the partitioner on a live topic without a migration plan.** New
  events jump to new partitions while older events for the same key remain on
  the old partitions, which can break stateful consumers during the cutover.

## Try it

`order-events` is pre-seeded with 40 `created` events written by the Java
order service. Run the starter and notice how many orders end up split across
partitions, then configure the Python payments producer so every `paid` event
lands on the exact same partition as its order's `created` event.

### What to look for

All 40 `paid` events land on the same partition as their matching `created`
event (`java-placement` and `together` checks pass), with zero orders split
across two partitions.
