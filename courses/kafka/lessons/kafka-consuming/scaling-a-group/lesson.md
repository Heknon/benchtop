---
title: More consumers than partitions
summary: Add two consumers to a four-member group on a four-partition topic and measure what the new members do.
kind: experiment
stage: failure
minutes: 8
concepts: [consumer-groups]
assumes: [The poll loop]
sources:
  - target/kafka_2.13-4.3.2/bin/kafka-consumer-groups.sh
experiment:
  hypothesis: Six consumers in one group on a four-partition topic all get work, so no member sits idle.
  steady_state:
    backend: victoriametrics
    query: 'max(orders_trial{trial="scaling-a-group",metric="idle_members"})'
    label: members with no partition
    threshold: 0
  baseline_s: 30
  inject: {lab: {trial: scaling-a-group, partitions: 4, first: 4, added: 2, add_after_s: 20, hold_s: 70, rate: 200}}
  duration_s: 80
  recovery_s: 20
quiz:
  questions:
    - id: outcome
      kind: outcome
      prompt: Did the hypothesis hold?
      options:
        - {id: held, label: Held}
        - {id: rejected, label: Rejected}
        - {id: aborted, label: Aborted}
      explanation: A partition is assigned to at most one member of a group. With four partitions there are four assignments to hand out, whatever the number of members.
    - id: idle
      kind: value
      prompt: After the two new consumers joined, how many members of the group held no partition at all?
      window: [70, 105]
      options:
        - {id: none, label: "None", min: -0.5, max: 0.5}
        - {id: one, label: "One", min: 0.5, max: 1.5}
        - {id: two, label: "Two", min: 1.5, max: 2.5}
        - {id: more, label: "Three or more", min: 2.5, max: 100}
      explanation: Six members, four partitions, at most one member per partition. The two members without a partition stay in the group, heartbeat and poll, and receive nothing.
      hint: Read the line after the second step, about 50 seconds into the run.
    - id: scale
      prompt: The group above is still too slow. Which change lets more members do work?
      options:
        - {id: partitions, label: "Add partitions to the topic, then add members up to the new count"}
        - {id: members, label: "Start more members in the same group with the same settings"}
        - {id: fetch, label: "Raise `max.poll.records` so each member receives bigger batches"}
        - {id: groups, label: "Start the extra members under a second `group.id` on the same topic"}
      answer: partitions
      explanation: "The partition count is the ceiling on parallelism inside one group. A second group does not share the work: it reads every record again. Bigger batches can help each member, but do not add members. Adding partitions moves keys to other partitions, so plan it (see Adding partitions in the basics)."
    - id: describe
      prompt: "On a real group, what does `kafka-consumer-groups.sh --describe --group payments --members` show for a member that has nothing to do?"
      options:
        - {id: zero, label: "The member, with `#PARTITIONS` 0"}
        - {id: absent, label: "Nothing: idle members leave the group after a while"}
        - {id: lag, label: "The member, with a lag that grows over time"}
        - {id: error, label: "An error saying the group has too many members"}
      answer: zero
      explanation: "An idle member is a full member: it joins, heartbeats and takes part in every rebalance. `--members` lists it with no partitions. It is a hot spare that takes over a partition when another member leaves."
---

Traffic doubles during a flash sale, and your `payments` consumer group starts
falling behind. The deployment currently runs four pods reading from a
four-partition topic. Someone scales the deployment from four pods to six,
expecting throughput to climb by 50%.

Does adding two more consumers to the same group actually share the load across
all six pods, or does the topic's partition count change what happens?

## How a group divides work

A Kafka topic is split into **partitions**, each an ordered, append-only log.
Records with the same key land in the same partition so consumers can observe
them in order.

When consumers share a `group.id`, the cluster coordinates them as a single
**consumer group**. Whenever a member joins or leaves, the group runs a
**rebalance**: an **assignor** maps the topic's partitions onto the active
members of the group.

```text
topic: work (4 partitions)

   p0     p1     p2     p3
   |      |      |      |
   m1     m2     m3     m4     m5     m6
                               ?      ?
```

The CLI tool `kafka-consumer-groups.sh --describe --group <name> --members`
lets you inspect every member currently in a group, showing its client ID,
host, and `#PARTITIONS` (how many partitions it owns). Passing `--verbose`
prints the exact partition list for each member.

## What this experiment runs

The lab's `lab` service runs a self-contained trial on a dedicated topic so it
does not disturb the rest of the order platform:

1. **Baseline (30 s).** The trial is idle; the chart reflects any previous run.
2. **Inject (80 s).** The trial creates `trial-scaling-a-group-work` with four
   partitions and produces 200 records per second. Four consumers join one
   group. Twenty seconds into the phase, two additional consumers join the same
   group with identical settings.
3. **Recovery (20 s).** All consumers close and the trial topic is removed.

Every second, the trial emits `orders_trial{trial="scaling-a-group"}` with four
metrics:

- `members`: total consumers registered in the group.
- `idle_members`: members whose current partition assignment is empty.
- `busy_members`: members that received at least one record in the last 5
  seconds.
- `max_partitions_per_member`: the highest partition count held by any single
  member.

The steady-state chart tracks `idle_members`.

## Try it

Predict whether the hypothesis holds, start the experiment, and watch the chart
across both phases of the inject window (before and after the two new members
join at the 20-second mark). Once the run completes, open Explore and plot
`orders_trial{trial="scaling-a-group"}` to compare all four metrics together.

### What to look for

Watch what happens to `idle_members`, `members`, and `busy_members` right after
the fifth and sixth consumers join the group.
