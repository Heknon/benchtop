---
title: Eager versus cooperative rebalancing
summary: Measure how long the members already in a group stop processing when one more member joins, with the eager range assignor and with cooperative-sticky.
kind: experiment
stage: options
minutes: 10
concepts: [rebalancing]
assumes: [Committing on revoke]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/CooperativeStickyAssignor.java
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#PARTITION_ASSIGNMENT_STRATEGY_CONFIG
experiment:
  hypothesis: When a fourth member joins, the three members already in the group keep processing, whichever assignor the group uses; none of them is left without partitions for more than half a second.
  steady_state:
    backend: victoriametrics
    query: 'max(orders_trial{trial="cooperative-rebalancing",metric="pause_ms"})'
    label: mean time without partitions after the join (ms)
    threshold: 500
  baseline_s: 30
  inject: {lab: {trial: cooperative-rebalancing, partitions: 6, rate: 300, settle_s: 15, after_s: 15, record_ms: 20}}
  duration_s: 100
  recovery_s: 25
quiz:
  questions:
    - id: outcome
      kind: outcome
      prompt: Did the hypothesis hold?
      options:
        - {id: held, label: Held}
        - {id: rejected, label: Rejected}
        - {id: aborted, label: Aborted}
      explanation: The hypothesis covers both assignors, and one scene is enough to break it. Under the eager protocol every member hands back every partition at the start of the rebalance and waits for the others before it gets any back.
    - id: eager
      kind: value
      prompt: In the first scene (`range`, eager), how long on average was each of the three original members left without any partition after the fourth joined?
      window: [75, 92]
      unit: " ms"
      options:
        - {id: none, label: "Under 0.1 s", min: -1, max: 100}
        - {id: short, label: "0.1 s to 0.5 s", min: 100, max: 500}
        - {id: mid, label: "0.5 s to 3 s", min: 500, max: 3000}
        - {id: long, label: "3 s or more", min: 3000, max: 1000000}
      explanation: "Each member revokes everything when it notices the rebalance, which happens at its next poll. A member in the middle of a two-second batch rejoins late, and everyone who rejoined early sits without partitions until it does. The three members were a third of a batch apart, so the last one noticed 1.33 s after the first and the middle one 0.67 s after: a mean of about 0.67 s, which is what four runs on this lab measured (665 to 679 ms)."
      hint: Read the line between about 75 and 92 seconds, after the first value appears.
    - id: cooperative
      kind: value
      prompt: In the second scene (`cooperative-sticky`), how long on average was each original member left without any partition?
      window: [105, 128]
      unit: " ms"
      options:
        - {id: none, label: "Under 0.1 s", min: -1, max: 100}
        - {id: short, label: "0.1 s to 0.5 s", min: 100, max: 500}
        - {id: mid, label: "0.5 s to 3 s", min: 500, max: 3000}
        - {id: long, label: "3 s or more", min: 3000, max: 1000000}
      explanation: "A cooperative member only gives up the partitions that move to the newcomer, and keeps processing the others throughout both rounds. Each original member had two partitions and lost at most one, so none was ever empty-handed. Three runs on this lab measured 0 ms each time. The moved partitions themselves did wait: about three seconds, for the second round."
      hint: Read the line after the second value appears, late in the run.
    - id: migrate
      prompt: Your group runs `range` today. How do you switch it to `cooperative-sticky` without stopping it?
      options:
        - {id: twostep, label: "Roll out `cooperative-sticky,range` to every member, then a second rollout with only `cooperative-sticky`"}
        - {id: onestep, label: "Roll out `cooperative-sticky` to members one by one; the group switches when the last one restarts"}
        - {id: broker, label: "Change the broker's `group.consumer.assignors`; clients pick it up at the next rebalance"}
        - {id: newgroup, label: "Start the new members under a new `group.id` and stop the old group once they have caught up"}
      answer: twostep
      explanation: "The group only uses a protocol every member supports. During the first rollout all members list both, so the group keeps using `range` (the common eager choice); once all members support cooperative, the second rollout removes `range` and the group goes cooperative. Mixing members that know only one of each makes the group fail to agree. The broker's assignors are for the KIP-848 protocol, and a new group id starts from scratch."
---

Every time a pod of the payments service starts, the whole group stops for a
moment. Lag graphs show a small sawtooth on every deploy and on every
autoscaling step, on every partition, not only on the ones that moved. The
cause is the shape of the classic rebalance, and one setting changes it.

## Two rebalance protocols

`partition.assignment.strategy` picks the assignor, and the assignor decides
the protocol:

- **Eager** (`range`, `roundrobin`): at the start of a rebalance every member
  revokes all of its partitions, rejoins, waits for the others, and receives a
  new assignment. Members notice a rebalance at their next `poll()`, so the
  slowest member sets the length of the pause for everyone.
- **Cooperative** (`cooperative-sticky`): members keep what they own while they
  rejoin. The assignor computes a sticky assignment, the members revoke only the
  partitions that must move, and a second, short rebalance hands those to their
  new owner. The Java `CooperativeStickyAssignor` doc: "allows for cooperative
  rebalancing while the StickyAssignor follows the eager rebalancing protocol",
  and "Users should prefer this assignor for newer clusters."

```text
eager:        m1 [0,1] -> [ ] ........ -> [0]
              m2 [2,3] -> [ ] ........ -> [2,3]
cooperative:  m1 [0,1] -> [0]  (keeps working on 0)
              m2 [2,3] -> [2,3]
              m4        -> ... round 2 -> [1]
```

In librdkafka the value is a list, `range,roundrobin` by default. Every member of
a group must support the protocol the group ends up with.

## What this experiment does

The trial runs one scene twice on its own six-partition topic, with 300 records
a second written to it:

1. Three members join and process records in batches of up to 100, 20 ms per
   record, so a full batch takes about two seconds. They are always behind, so
   every batch is full. Halfway through the settle time they step out of
   lockstep, a third of a batch apart, as independent consumers are.
2. After 15 seconds a fourth member joins.
3. For 15 seconds the trial measures, for each of the three original members,
   how long it held no partition at all, and publishes the mean as
   `orders_trial{trial="cooperative-rebalancing",metric="pause_ms"}`.

The first scene uses `range`, the second `cooperative-sticky`. The metric
`strategy` is 1 during the first scene and 2 during the second;
`members_paused` counts the original members that were empty-handed for over a
second.

Timeline: 30 s baseline, then 100 s of trial (the first value appears about 35
seconds into it, the second about 30 seconds later and stays until the trial
ends), then 25 s of recovery.

## Try it

Decide whether the hypothesis holds, start the experiment, and read both values
off the chart. In Explore, plot `orders_trial{trial="cooperative-rebalancing"}`
to see `max_pause_ms` and `members_paused` too.

### What to look for

Two plateaus, one per scene. Compare their heights, and compare `members_paused`
between the scenes.
