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
      explanation: "Each member revokes everything when it notices the rebalance at its next poll. A member mid-way through a two-second batch rejoins late, leaving everyone who rejoined early empty-handed until it arrives. With three members staggered a third of a batch apart, the mean pause is around two-thirds of a second (about 670 ms)."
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
      explanation: "A cooperative member only revokes the partitions that must move to the newcomer and keeps processing its remaining partitions across both rounds. Each original member started with two partitions and gave up at most one, so none was ever left with zero partitions (0 ms pause), though the moved partitions themselves waited for round two."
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

Every time a pod of the payments service deploys or scales up, your lag
dashboard shows a brief spike across *every* partition—even partitions that
never moved to a different pod. Why does adding one new consumer disrupt the
existing consumers, and how much difference does the choice of assignor make?

## Two classic rebalance protocols

In the classic consumer group protocol, `partition.assignment.strategy` picks
the assignor, and that assignor determines how partitions change hands during a
rebalance:

- **Eager (`range`, `roundrobin`)**: When a rebalance begins, every member
  gives up *all* of its partitions up front, sends a rejoin request, and waits
  until every other member has done the same before receiving a new assignment.
  Because a consumer only discovers a rebalance on its next `poll()`, a member
  in the middle of a slow batch holds up the rest of the group.
- **Cooperative (`cooperative-sticky`)**: Members keep owning and processing
  their current partitions during the first round. The assignor computes a
  sticky plan that moves as few partitions as possible; members revoke *only*
  the partitions that need to move, and a second round hands those revoked
  partitions to the newcomer.

```text
eager:        m1 [0,1] -> [ ] ........ -> [0]
              m2 [2,3] -> [ ] ........ -> [2,3]

cooperative:  m1 [0,1] -> [0] (keeps reading p0)
              m2 [2,3] -> [2,3]
              m4       -> ... round 2 -> [1]
```

In librdkafka, `partition.assignment.strategy` is a comma-separated list
(`range,roundrobin` by default). Every member in a group must agree on a common
protocol before a rebalance can succeed.

## What this experiment runs

The trial runs the same scaling scenario twice on its own six-partition topic
with 300 records per second flowing in:

1. Three consumers join and process records in batches of up to 100, spending
   20 ms per record (about two seconds per full batch). They run slightly
   staggered—a third of a batch apart—just like independent pods in production.
2. After 15 seconds, a fourth consumer joins the group.
3. Over the next 15 seconds, the trial measures how long each of the three
   original members held *zero* partitions, publishing the average as
   `orders_trial{trial="cooperative-rebalancing",metric="pause_ms"}`.

The first scene uses `range` (eager), and the second scene uses
`cooperative-sticky`. Alongside `pause_ms`, the trial emits `strategy` (`1` for
the first scene, `2` for the second), `max_pause_ms`, and `members_paused`
(original members left empty-handed for more than a second).

Timeline: 30 s baseline, 100 s trial (the first plateau appears around 35 s
into the trial and the second about 30 s later), and 25 s recovery.

## Try it

Predict whether the hypothesis holds across both assignors, start the
experiment, and read both plateaus off the chart. Afterward, open Explore and
plot `orders_trial{trial="cooperative-rebalancing"}` to compare `pause_ms`,
`max_pause_ms`, and `members_paused` side by side.

### What to look for

Look for two distinct plateaus on the chart—one for `range` and one for
`cooperative-sticky`—and compare their heights and how many original members
were left idle in each scene.
