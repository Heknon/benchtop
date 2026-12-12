---
title: Resetting a group's offsets
summary: Move a consumer group back to a point in time with kafka-consumer-groups.sh, once its members have stopped.
kind: task
stage: failure
minutes: 7
concepts: [seek-replay]
assumes: [Reading consumer lag]
sources:
  - target/kafka_2.13-4.3.2/bin/kafka-consumer-groups.sh
kafka:
  topics:
    - name: orders
      partitions: 3
      config: {retention.ms: "-1"}
      seed: {count: 300, key: "o-{i}", value: '{{"order_id": "o-{i}"}}', timestamp: "{1767225600000 + i * 1000}"}
  groups:
    - {name: payments, commit: {orders: end}}
  during:
    - {at_s: 0, join: {group: payments, hold_s: 20, assignor: range}}
runtime:
  timeout: 120
hints:
  - Read what the CLI printed after `--execute`. Did any offset change?
  - "`--describe --state` shows the group's state and member count. Which state lets a reset through?"
checks:
  - id: reset
    type: group
    title: "`payments` is committed at the first order of 00:02:30 on every partition"
    group: payments
    topic: orders
    committed: {0: 52, 1: 55, 2: 43}
    pass: "`payments` now starts at offsets 52, 55 and 43: the first orders written at 00:02:30."
  - id: shown
    type: output
    title: The CLI printed the new offsets it applied
    regex: "NEW-OFFSET[\\s\\S]*orders +\\d+ +\\d+"
    fail: "No table of new offsets with a row per partition appeared in the output."
---

After the tax bug of the last lesson, the team decides to replay through the
real payments service rather than a one-off script. The service reads from its
group's committed offsets, so the plan is: move the group's offsets back to
00:02:30, and let the service pick up from there. The first attempt prints an
error and changes nothing.

## Resetting with the CLI

`kafka-consumer-groups.sh --reset-offsets` rewrites a group's committed offsets.
It needs a scope (`--topic`, or `--all-topics`), a target, and an execution
mode:

| Target | Moves each partition to |
|---|---|
| `--to-datetime 2026-01-01T00:02:30.000Z` | the first offset at or after that time |
| `--by-duration PT1H` | the first offset at or after one hour ago |
| `--to-earliest`, `--to-latest` | the log start, the log end |
| `--shift-by -100` | 100 back from the committed offset |
| `--to-offset 40` | offset 40 on every partition in scope |

The mode is `--dry-run` (the default: print the plan, change nothing) or
`--execute`. Both print a table with `NEW-OFFSET` per partition. Without a
`Z` or an offset, `--to-datetime` reads the time in the machine's local time
zone.

## Only an empty group can be reset

Committed offsets belong to the group, and while members are running they
commit their own positions over anything you write. So the tool refuses unless
the group has no members, and leaves the offsets alone:

```text
Error: Assignments can only be reset if the group 'run-…payments' is inactive,
but the current state is Stable.
```

It still prints an empty `NEW-OFFSET` table after that, and exits 0. Stop the consumers first, check, then reset:

```sh
kafka-consumer-groups.sh ... --describe --group "$GROUP" --state
# GROUP  COORDINATOR (ID)  ASSIGNMENT-STRATEGY  STATE   #MEMBERS
# ...                      range                Stable  1
```

The state goes from `Stable` to `Empty` once the last member has left (a
crashed member counts until its session times out). On this lab, every CLI tool
needs `--command-config client.properties` for your run's credentials, and your
group's full name is `${KAFKA_PREFIX}payments`.

## Common traps

- **Resetting while a consumer runs.** Refused; and if you stop it a second too
  late, its last commit overwrites your reset.
- **Forgetting `--execute`.** The dry run prints the same table and changes
  nothing.
- **A local time.** `2026-01-01T00:02:30.000` without a zone is local time,
  hours off on a server that is not on UTC.

## Try it

A payments instance is still in the group when your script starts; it stops
about 20 seconds later. Make the starter wait until the group is empty, then
reset it to 2026-01-01 00:02:30 UTC.

### What to look for

The output shows the group's state going to `Empty`, then a table with one
`NEW-OFFSET` per partition, all different. The run takes about half a minute.
