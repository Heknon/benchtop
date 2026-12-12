---
title: Finding a hot partition
summary: Find the partition behind a consumer group's lag and the key that fills it, then write the orders with a key that spreads the load.
kind: task
stage: failure
minutes: 8
concepts: [hot-partitions, consumer-lag]
assumes: [Reading consumer lag]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/BuiltInPartitioner.java
  - target/kafka_2.13-4.3.2/bin/kafka-consumer-groups.sh
kafka:
  topics:
    - name: orders
      partitions: 3
      seed:
        count: 600
        key: "{'acme' if i % 10 < 7 else ['globex', 'initech', 'hooli'][i % 3]}"
        value: {order_id: "o-{i}", tenant: "{'acme' if i % 10 < 7 else ['globex', 'initech', 'hooli'][i % 3]}", amount_cents: "{900 + 13 * i}"}
    - {name: orders-v2, partitions: 3}
  groups:
    - {name: dashboard, commit: {orders: start}}
runtime: {timeout: 90}
hints:
  - "`kafka-consumer-groups.sh --describe` shows LAG per partition. Is the backlog spread evenly?"
  - "The console consumer can read one partition (`--partition`) and print keys (`--formatter-property print.key=true`). Count them with `sort | uniq -c`."
  - "A key decides the partition. Which field of an order has many distinct values and still keeps what must stay in order together?"
checks:
  - id: answer
    type: output
    title: The script names the hot partition and its key
    json: {hot_partition: 2, hot_key: acme}
    fail: "The last JSON line printed does not name the partition with the backlog and the key that fills it."
    pass: "Partition 2 holds 420 of the 600 orders (70%), all keyed `acme`."
  - id: rewritten
    type: records
    title: "`orders-v2` holds all 600 orders, keyed"
    topic: orders-v2
    count: 600
    keyed: true
    pass: "`orders-v2` holds the 600 orders, each with a key."
  - id: spread
    type: records
    title: "No partition of `orders-v2` holds more than 40% of the orders"
    topic: orders-v2
    max_partition_share: 0.4
    pass: "The new key spreads the orders: no partition of `orders-v2` holds more than 40%."
---

The dashboard group on `orders` is minutes behind. The team added two consumers, then
three more, and the lag did not move. One consumer is pinned at 100% CPU; the others are
idle.

## One key, one partition

The producer chooses a partition by hashing the record's key: every record with the same
key goes to the same partition, which is what keeps one key's records in order. A
partition is read by one consumer of a group at a time. So if one key carries most of
the traffic, one partition does too, and one consumer does all the work however many
you add. That partition is **hot**.

The orders here are keyed by tenant, and one tenant places most of them:

```text
partition 0: initech, hooli   120 orders
partition 1: globex            60 orders
partition 2: acme             420 orders  <- one consumer
```

(Records without a key are spread differently: the producer sticks to one partition per
batch and switches, which `BuiltInPartitioner` implements in the Java client.)

## Finding it

**Lag** is how far a group's committed offset trails the end of each partition.
`kafka-consumer-groups.sh --describe` prints it per partition, and a hot partition shows
as one row with most of it:

```sh
kafka-consumer-groups.sh --bootstrap-server "$KAFKA_BOOTSTRAP" \
  --command-config client.properties --describe --group "$GROUP_DASHBOARD"
```

Then read that partition alone and count its keys:

```sh
kafka-console-consumer.sh ... --topic "$TOPIC_ORDERS" --partition 2 \
  --offset earliest --timeout-ms 10000 \
  --formatter-property print.key=true --formatter-property print.value=false \
  | sort | uniq -c | sort -rn
```

## Choosing a better key

A key should have many distinct values with similar traffic, and still group what must
stay in order. The order id fits when each order's events only need ordering among
themselves. Keying by tenant plus a suffix (`acme-eu`) only moves the hot spot.

## Common traps

- Adding consumers or partitions. With one key carrying 70%, one partition still carries
  70%.
- Re-keying by a field with only a handful of values, such as region or status.
- Losing per-entity order. If a consumer relies on seeing one tenant's orders in sequence,
  re-keying by order id breaks that; check before you change the key.

## Try it

The `dashboard` group has committed offset 0 on every partition of `orders`, so its lag
shows where the 600 orders sit. Find the partition with the backlog and the key that fills
it, print them as JSON, then write every order to `orders-v2` with a key that spreads them.

### What to look for

LAG 120, 60 and 420 for partitions 0, 1 and 2 on this lab; partition 2 holds only `acme`.
Keyed by order id, the 600 orders landed 208, 187 and 205 per partition here (31% to 35%); the console producer hashes keys with murmur2.
