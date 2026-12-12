---
title: Consuming after a cluster failover
summary: What changes for the payments consumers when they move from a failed cluster to its MirrorMaker 2 copy - topic names, committed offsets, the last records and who may write.
kind: quiz
stage: failure
minutes: 6
concepts: [multi-cluster]
assumes: [The poll loop]
sources:
  - target/kafka-4.3.2-src/connect/mirror/src/main/java/org/apache/kafka/connect/mirror/MirrorSourceConnector.java
quiz:
  questions:
    - id: topic
      prompt: "MirrorMaker 2 copies cluster `east` to cluster `west` with the default replication policy. The `east` cluster is down. Which topic on `west` should the `payments` group subscribe to?"
      options:
        - {id: a, label: "`orders`, since MirrorMaker 2 keeps topic names as they are"}
        - {id: b, label: "`east.orders`, the source alias, a dot, then the name"}
        - {id: c, label: "`orders.east`, the name, a dot, then the source alias"}
        - {id: d, label: "`mm2-orders`, the prefix every mirrored topic gets"}
      answer: b
      explanation: "The default policy names a remote topic `<source alias>.<topic>`: `formatRemoteTopic()` in MirrorSourceConnector turns `orders` from `east` into `east.orders`. The prefix keeps two-way mirroring from looping and tells you where the records came from. A consumer that fails over must subscribe to the new name, or to both names with a pattern."
      hint: Two clusters can each have their own `orders`. How does the copy stay apart from the local one?
    - id: offsets
      prompt: "On `east`, `payments` had committed offset 51,200 on partition 0. `sync.group.offsets.enabled` is true and the group has no members on `west` yet. Where does it start on `east.orders` partition 0?"
      options:
        - {id: a, label: "At offset 51,200: offsets are the same on both clusters"}
        - {id: b, label: "At a translated offset, at or a little before that point"}
        - {id: c, label: "At the end of the partition, after the newest copied record"}
        - {id: d, label: "At `auto.offset.reset`, since offsets never cross clusters"}
      answer: b
      explanation: "Offsets on the copy are not the source's offsets: transaction markers, compaction and retries make them drift. MirrorMaker 2 records offset syncs (pairs of source and target offsets) and the checkpoint connector translates each group's position from the latest sync at or below it, plus at most one. That errs early, never late, so the group reads some orders again rather than skipping any. It writes the translated offset into the `west` group only while that group is empty."
    - id: missing
      prompt: "Producers on `east` were acknowledged (acks=all) for 40 orders in the last seconds before the outage. None of them is on `east.orders`. What is the likeliest reason?"
      options:
        - {id: a, label: "Mirroring is asynchronous, and they had not been copied yet"}
        - {id: b, label: "Offset translation skipped them when the group moved over"}
        - {id: c, label: "acks=all should have stopped this; the producers were misconfigured"}
        - {id: d, label: "MirrorMaker 2 drops records that were produced idempotently"}
      answer: a
      explanation: "acks=all means the records reached the in-sync replicas of `east`. MirrorMaker 2 is a separate consumer and producer that copies them later, so anything not yet copied when `east` failed exists only on `east`. They come back if `east` does; plan for that gap (and for reconciling it) rather than for zero loss. Translation cannot hide records: it only places the group early."
    - id: write
      prompt: "After the failover, the order service on `west` writes to `east.orders` and gets TopicAuthorizationException, though its principal had ALL on `orders` on `east`. Why?"
      options:
        - {id: a, label: "ACLs are never copied, so the principal has nothing on `west`"}
        - {id: b, label: "The principal's password differs between the two clusters"}
        - {id: c, label: "Copied ACLs lose WRITE: only MirrorMaker 2 writes remote topics"}
        - {id: d, label: "Remote topics are read-only until `east` is removed from config"}
      answer: c
      explanation: "MirrorSourceConnector copies topic ACLs but skips ALLOW WRITE entries (`shouldReplicateAcl()`) and turns ALLOW ALL into READ (`targetAclBinding()`). A remote topic is MirrorMaker 2's output; if applications wrote to it too, a later re-sync would mix two histories. Producers on `west` write to a local `orders`, which consumers then read along with `east.orders`."
---

The `east` cluster has failed. MirrorMaker 2 has been copying it to `west`, and the
payments consumers are being pointed at `west`. A copy of a cluster is not the same
cluster: names, offsets and permissions all differ.

## What MirrorMaker 2 copies

MirrorMaker 2 runs as Kafka Connect connectors. `MirrorSourceConnector` reads each topic
on the source and writes it to a **remote topic** on the target, named
`<source alias>.<topic>` by the default replication policy. It also copies topic
configs, new partitions and topic ACLs. `MirrorCheckpointConnector` turns each consumer
group's committed offsets into target offsets, using offset syncs that the source
connector writes while it copies.

```text
east                          west
orders  p0  ...51,200 ...  -> east.orders  p0  ...49,870 ...
payments committed 51,200     checkpoint: payments -> 49,870
                              (from the latest offset sync)
```

The two offsets differ because the copy is a new log. Translation picks the latest
known pair at or below the group's position, so a group that moves over reprocesses a
little rather than skipping. With `sync.group.offsets.enabled=true` the translated
offsets are committed into the `west` group, but only while it has no active members.

A consumer that should follow either cluster can subscribe by pattern:

```python
consumer.subscribe(["^(east\\.)?orders$"])
```

## Common traps

- Assuming the copy is current. Replication is asynchronous; the last records acked on
  the source may not be on the target when it fails.
- Starting the group on `west` before its offsets were synced, or with a member already
  active there. The checkpoint is not applied, and `auto.offset.reset` decides instead.
- Writing to the remote topic after failover. Copied ACLs drop WRITE on purpose.

## Try it

Answer the four questions about the payments failover. Each explanation points at the
part of MirrorMaker 2 that decides the answer.

### What to look for

The answers come back to two facts: the copy is a different log with its own names and
offsets, and it lags behind the source.
