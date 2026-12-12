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

A consumer group is slow, so someone scales the deployment from four pods to
six. The dashboards show six healthy consumers, CPU per pod drops, and lag does
not move. Nothing is broken: the extra pods were never going to get anything to
do.

## How a group divides the work

The unit of work in a group is the **partition**. When the members change, the
group **rebalances**: one member (the leader, for the classic protocol) runs the
**assignor**, which hands out every partition of the subscribed topics to
exactly one member. A partition is never split between two members of the same
group; that is what keeps records of one key in order.

```text
topic: work (4 partitions)

   p0     p1     p2     p3
   |      |      |      |
   m1     m2     m3     m4     m5     m6
                               ?      ?
```

`kafka-consumer-groups.sh --describe --group <name> --members` lists every
member with its client id, host and `#PARTITIONS`; `--verbose` adds the
assignment itself.

## What this experiment does

The lab's `lab` service runs the trial on topics of its own, so it does not
touch the order platform:

1. **Baseline (30 s).** Nothing runs; the chart may still show the last run's
   value.
2. **Inject (80 s).** The trial creates `trial-scaling-a-group-work` with four
   partitions and writes 200 records per second to it. Four consumers join one
   group. Twenty seconds later two more consumers join the same group with the
   same settings.
3. **Recovery (20 s).** The consumers close and the topic is deleted.

Every second the trial publishes `orders_trial{trial="scaling-a-group"}` with
`metric` set to `members`, `idle_members` (members whose assignment is empty),
`busy_members` (members that received a record in the last five seconds) and
`max_partitions_per_member`. The chart follows `idle_members`.

## Try it

Pick whether you think the hypothesis holds, start the experiment, and watch
the line through both steps of the inject phase. Then open Explore and plot
`orders_trial{trial="scaling-a-group"}` to see all four metrics side by side.

### What to look for

Compare `members` with `busy_members` after the second step. On this lab two
runs of the trial measured the same split each time.
