---
title: Restarts without rebalances
summary: Give each consumer a stable group.instance.id so that restarting a pod does not move partitions around the group.
kind: code
stage: options
minutes: 7
concepts: [static-membership]
assumes: [Committing on revoke]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#GROUP_INSTANCE_ID_CONFIG
kafka:
  topics:
    - name: orders
      partitions: 4
      seed: {count: 3000, key: "o-{i}", value: '{{"order_id": "o-{i}"}}'}
  groups: [payments]
  watch: [payments]
runtime:
  timeout: 80
  instances: 2
  crash: {after_s: 8, instances: [1]}
  restart_delay_s: 12
hints:
  - "Watch the group's history in the run's panel: what happens to `payments-1`'s partitions while it is down, and again when it comes back?"
  - The coordinator only waits for a member it can recognise when it returns. What would make a restarted pod the same member as before?
checks:
  - id: no-moves
    type: group
    title: Restarting `payments-1` did not change the group's assignment
    group: payments
    rebalances: "<=1"
    fail: "The lab saw `payments`' assignment change more than once: the restart moved partitions between the pods."
    pass: The assignment changed at most once, when the second pod first joined; the restart moved nothing.
  - id: back
    type: sink
    title: The restarted pod processed orders again
    where: {pod: "1"}
    attempts: 2
---

Rolling deploys of the payments service take a minute per pod. Every pod that
goes down triggers a rebalance, and so does every pod that comes back. With the
eager protocol each rebalance stops every member, so a six-pod deploy is twelve
pauses for the whole group, and each moved partition starts again from its last
committed offset.

## Static members

A normal (dynamic) member gets a new member id every time it starts. When the
old process dies, the coordinator removes it once `session.timeout.ms` passes
without a heartbeat and rebalances its partitions to the others; when the new
process starts, it joins as a stranger and the group rebalances again.

A **static member** sets `group.instance.id`. The doc string:

> If set, the consumer is treated as a static member, which means that only one
> instance with this ID is allowed in the consumer group at any time. This can
> be used in combination with a larger session timeout to avoid group
> rebalances caused by transient unavailability (e.g. process restarts).

A static member does not send a leave request when it closes, and when a member
with the same instance id comes back, the coordinator hands it the old member's
partitions without a rebalance. Nobody else notices.

```text
dynamic:  p1 dies -> (session timeout) rebalance -> p1 back -> rebalance
static:   p1 dies -> partitions wait          -> p1 back, same partitions
                     |<-- session.timeout.ms -->|
```

The partitions of the missing member are not read while it is away. So the
session timeout must be longer than a restart, and short enough that a pod
that really died is replaced in acceptable time. The id must be stable per pod
and unique in the group: a StatefulSet pod name works, a random UUID does not.

## Common traps

- **The same id on two running pods.** "Only one instance with this ID is
  allowed": the second fences the first, which fails with a fatal error.
- **A session timeout shorter than the restart.** The coordinator gives up on
  the member and rebalances anyway.
- **An id generated at start-up** (a UUID, a timestamp). Every start is a new
  member again.

## Try it

The lab runs two copies, `payments-1` and `payments-2`, kills `payments-1`
eight seconds in, and starts it again twelve seconds later. Change the starter
so that the restart leaves the group's assignment as it was.

### What to look for

In the group's history, `payments-2` keeps the same partitions for the whole
run, and `payments-1` comes back with the ones it had. The output shows
`payments-1 assigned` with the same partitions on both starts.
