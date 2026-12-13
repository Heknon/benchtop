---
title: Deleting with tombstones
summary: Rebuild a customer cache from a compacted topic, deletes included.
kind: code
stage: failure
minutes: 8
concepts: [compaction]
assumes: [Compacted topics as tables]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#DELETE_RETENTION_MS_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#MIN_COMPACTION_LAG_MS_CONFIG
kafka:
  topics:
    - name: customers
      partitions: 3
      config: {cleanup.policy: compact}
      seed: {file: _customers.jsonl}
  groups: [cache]
runtime:
  timeout: 40
hints:
  - Count the records whose value is `None` in the output, and look at their keys.
  - A tombstone can arrive for a key your cache has never seen. What does your code do then?
  - One customer was deleted and then signed up again. In what order does your consumer see those records?
checks:
  - id: size
    type: sink
    title: The cache holds exactly the customers that still exist
    count: 23
    unique: customer_id
    pass: The cache holds the 23 customers that still exist, each once.
  - id: deleted
    type: sink
    title: Deleted customers are not in the cache
    where: {customer_id: "~^c-(103|104|111|112|121|125|129|901|902)$"}
    count: 0
    fail: The cache still holds customers that were deleted on the topic.
    pass: None of the 7 deleted customers is in the cache.
  - id: latest
    type: sink
    title: Every customer has their latest email
    where: {email: "~@new\\.example$"}
    count: 9
    pass: The 9 customers whose email changed have the new one.
  - id: clean
    type: exit
    title: The program exits cleanly
---

A support tool rebuilds its in-memory customer cache at startup by reading the
compacted `customers` topic from offset 0. Weeks after customers close their
accounts, they still show up in the tool. The accounts service insists it
deleted them: whenever a customer closes an account, it writes a record with
that customer's key and a `null` value.

In an append-only log, you cannot reach back into an old segment and erase a
row in place. Instead, Kafka represents a delete on a compacted topic with a
**tombstone**: a record with a key and a `null` (`None`) value. A tombstone
tells both consumers and the log cleaner that the key no longer exists.

## The lifecycle of a tombstone

When the log cleaner compacts a partition containing a tombstone, it removes
every earlier record for that key — but it does **not** immediately erase the
tombstone itself:

```text
  written:         c-104:{old}  c-104:{new}  c-104:null
  compacted:                                 c-104:null
  after delete.retention.ms:                 (removed)
```

Why keep the tombstone around at all? Because downstream consumers might still
be catching up from an earlier offset. If the cleaner deleted the tombstone
instantly, a consumer that already had `c-104` in its local database or cache
would never see the delete marker and would keep `c-104` forever.

Two topic settings govern this window:

- **`delete.retention.ms`** (24 hours by default): how long a tombstone stays
  in a cleaned segment before the cleaner is allowed to purge it completely.
  After that window expires, the key disappears from the topic without a trace.
- **`min.compaction.lag.ms`** (0 by default): the minimum time any record must
  remain uncompacted, protecting recent history for consumers that need to see
  intermediate updates.

## Handling tombstones in a consumer

To a consumer, a tombstone is just another message whose `msg.value()` is
`None`. Rebuilding a table from a compacted topic means applying every record
in offset order — inserting or updating when a value is present, and removing
the key when the value is `None`:

```python
key = msg.key().decode()
if msg.value() is None:
    cache.pop(key, None)
else:
    cache[key] = json.loads(msg.value())
```

Notice two subtle details that make this safe:

1. `cache.pop(key, None)` never raises `KeyError`. After compaction, a
   tombstone may be the *only* record remaining for a key, so your consumer can
   receive a delete for a customer it has never seen.
2. If a customer closes their account and later signs up again under the same
   key, Kafka guarantees all records for that key land on the same partition in
   write order: the consumer applies the delete first, then the new sign-up,
   and ends up with the active customer.

> [!WARNING]
> If a stateful consumer stays offline longer than `delete.retention.ms` and
> then resumes from its last committed offset, tombstones written while it was
> away may already have been purged. The consumer misses those deletes and
> retains stale rows until it rebuilds its state from offset 0.

## Common traps

- **Ignoring `msg.value() is None` as empty/corrupt messages**: the starter
  skips null values with `continue`, which causes every deleted customer to
  survive in the cache.
- **Using `del cache[key]` instead of `cache.pop(key, None)`**: crashes with
  `KeyError` whenever the topic contains a tombstone for a key that was never
  inserted (for instance, after compaction purged earlier values).
- **Applying deletes out of order or in a separate pass**: if a key was
  deleted and then re-created, processing tombstones after values wipes out the
  re-created customer. Always apply updates and tombstones in log order.

## Try it

`customers` holds sign-ups, email updates, deletes, and a re-signup. The
starter reads the topic from offset 0, builds `cache`, and writes each entry to
`kafkalab.sink`, but currently skips tombstones. Update it so deletes remove
the customer safely without crashing on unknown keys.

### What to look for

23 active customers in the sink (fewer than the starter produces), zero deleted
customers remaining, all updated emails reflected, and a clean exit even when
tombstones arrive for keys the cache never saw.
