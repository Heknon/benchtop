---
title: Debugging from the command line
summary: Find a consumer group's lag and the record at one offset with the Kafka CLI.
kind: task
stage: options
minutes: 7
concepts: [cli-tools, consumer-lag]
assumes: [Your first records]
sources:
  - target/kafka_2.13-4.3.2/bin/kafka-consumer-groups.sh
  - target/kafka_2.13-4.3.2/bin/kafka-get-offsets.sh
  - target/kafka_2.13-4.3.2/bin/kafka-console-consumer.sh
kafka:
  topics:
    - name: shipments
      partitions: 3
      seed: {count: 60, key: "s-{i}", value: "ship-{rng.randint(10000, 99999)}", partition: "{i % 3}"}
  groups:
    - {name: tracker, commit: {shipments: {0: 5, 1: 12, 2: 3}}}
runtime:
  timeout: 90
hints:
  - Every tool needs `--bootstrap-server` and `--command-config client.properties`; the starter puts both in `$CONN`. Group and topic names are in `$GROUP_TRACKER` and `$TOPIC_SHIPMENTS`.
  - "`kafka-consumer-groups.sh --describe --group` prints one row per partition with the committed offset, the log end and their difference."
  - "`kafka-console-consumer.sh` can start at a given `--partition` and `--offset`, and stop after `--max-messages`."
checks:
  - id: lag
    type: report
    title: You printed `tracker`'s lag on each partition
    fact: lag
    group: tracker
    topic: shipments
    pass: "Your lag matches the cluster on all 3 partitions: 15, 8 and 17."
  - id: value
    type: report
    title: You printed the value at partition 1, offset 7
    fact: seeded
    key: value
    field: value
    pass: You printed the record at partition 1, offset 7, and it matches.
  - id: clean
    type: exit
    title: The script exits cleanly
---

A downstream team says `tracker` is "stuck". Before reading any code you want
two facts: how far behind the group is on each partition, and what the record
it would read next on partition 1 looks like. The Kafka CLI answers both
without writing a program.

The tools in `bin/` all connect the same way: `--bootstrap-server` for where
the cluster is and `--command-config` for a properties file with the security
settings. On this lab `client.properties` holds your run's SASL credentials.

**Lag** is how far a group is behind: for each partition, the log end offset
minus the group's committed offset.

```text
kafka-consumer-groups.sh $CONN --describe --group "$GROUP_TRACKER"

GROUP  TOPIC  PARTITION  CURRENT-OFFSET  LOG-END-OFFSET  LAG ...
```

`CURRENT-OFFSET` is the committed offset (the next record the group will
read), `LOG-END-OFFSET` is where the next write goes, and `LAG` the
difference. A group with no running members still shows its committed offsets,
under a line saying it has no active members.

To look at one record, point `kafka-console-consumer.sh` at it:

```text
kafka-console-consumer.sh $CONN --topic "$TOPIC_SHIPMENTS" \
  --partition <p> --offset <o> --max-messages 1
```

With `--partition` the console consumer assigns itself that partition instead
of joining a group, so it commits nothing. It prints values only, one per line;
`--property print.offset=true` (and `print.key`, `print.partition`) add more.
`kafka-get-offsets.sh --topic T --time -1` prints each partition's log end,
`--time -2` its log start.

## Common traps

- **Forgetting the connection options.** Without `--command-config` the tool
  cannot authenticate, retries, and times out with a vague error.
- **Off by one.** The record "at offset 7" is the eighth record of the
  partition. `--from-beginning` and `--max-messages 1` read offset 0, or the
  log start.
- **Reading through a group.** A console consumer started with `--group`
  joins that group and commits as it reads: pointed at a real group, it moves
  that group's position.

## Try it

The lab put 60 records on `shipments`, 20 per partition, with random values per
run, and committed offsets for `tracker`. Fill in the two commands in the
starter. It prints one JSON line with the lag per partition, and one with the
value.

### What to look for

The group's table, three lag numbers that add up to 40, and a value of the form
`ship-NNNNN`.
