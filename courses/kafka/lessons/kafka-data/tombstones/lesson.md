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

A support tool keeps a cache of customers, rebuilt at start-up from the compacted
`customers` topic. Customers who closed their accounts keep turning up in it, weeks
after they asked to be deleted. The service that deletes them says it does: it
writes a record for the customer with no value.

On a compacted topic that record is how you delete. A **tombstone** is a record with a
key and a null value. It means "this key no longer exists", and the cleaner treats it
that way: when it compacts, it drops every earlier record for the key and keeps the
tombstone, for a while.

```text
 written:    c-104:{old}  c-104:{new}  c-104:null
 compacted:                            c-104:null
 after delete.retention.ms:            (nothing)
```

How long is "a while" is `delete.retention.ms`, one day by default: the time a
tombstone stays in a cleaned segment, so that consumers still catching up see the
delete. After it, the tombstone is removed too, and a consumer that reads the topic
later never learns the key existed. `min.compaction.lag.ms` is the other side: the
minimum age of a record before the cleaner may compact it away, so that recent
history stays readable.

For a consumer, a tombstone arrives like any record, with `msg.value()` returning
`None`. Rebuilding state means applying each record in order: set the key on a value,
remove it on a tombstone.

```python
key = msg.key().decode()
if msg.value() is None:
    cache.pop(key, None)
else:
    cache[key] = json.loads(msg.value())
```

Order matters only within a key, and Kafka keeps it: every record for a key is on the
same partition, in the order it was written.

## Common traps

- Skipping records with a `None` value as noise. Deleted entities come back in
  every rebuild.
- `del cache[key]` on a tombstone. After compaction the tombstone can be all that
  is left of a key, so the consumer meets a delete for something it never saw.
- A consumer that is offline longer than `delete.retention.ms` and then resumes
  from its committed offsets. The tombstones it would have read may be gone, and
  the stale entries stay in its state.

## Try it

`customers` holds sign-ups, email changes and deletes, as written. The starter
rebuilds the cache and stores every entry with `kafkalab.sink`. Make it honour
deletes.

### What to look for

Fewer customers than the starter stores, none of the deleted ones, and no crash on
deletes for customers the cache never held.
