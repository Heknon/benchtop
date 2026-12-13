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

A downstream team messages you: *"The `tracker` consumer group on `shipments`
is stuck!"* Before opening an IDE or writing a single line of Python, you need
two concrete facts straight from the cluster: **how far behind** `tracker` is
on every partition, and **what the record at a specific offset actually looks
like**. Kafka's bundled CLI tools answer both in seconds.

### Connecting the Kafka CLI tools

Every script in Kafka's `bin/` directory connects the same way:

- `--bootstrap-server` points to the cluster's broker address.
- `--command-config client.properties` supplies the security settings (here,
  your run's SASL credentials).

`starter.sh` bundles both flags into `$CONN`, and provides the exact topic and
group names in `$TOPIC_SHIPMENTS` and `$GROUP_TRACKER`.

### Checking consumer lag with `kafka-consumer-groups.sh`

**Consumer lag** measures how many unread records sit ahead of a consumer group
on each partition:

```text
partition: [0][1]...[4][5][6]...[19]  LOG-END-OFFSET = 20
                        ^
                 CURRENT-OFFSET = 5   -->  LAG = 20 - 5 = 15
```

Ask the cluster for a group's offsets and lag with:

```text
kafka-consumer-groups.sh $CONN \
  --describe --group "$GROUP_TRACKER"
```

The command prints one row per partition with columns including `GROUP`,
`TOPIC`, `PARTITION`, `CURRENT-OFFSET` (the group's committed offset — the next
record it will read), `LOG-END-OFFSET` (where the next produced record goes),
and `LAG` (`LOG-END-OFFSET - CURRENT-OFFSET`). Even when a group has zero
running consumers, `--describe` still prints its committed offsets and lag
right below a notice that the group has no active members.

### Inspecting one record with `kafka-console-consumer.sh`

To inspect a single record at an exact partition and offset without touching
any consumer group:

```text
kafka-console-consumer.sh $CONN --topic "$TOPIC_SHIPMENTS" \
  --partition <p> --offset <o> --max-messages 1
```

Walking through each flag:

- `--partition <p>` assigns that single partition directly instead of joining a
  consumer group, so it **commits nothing** and cannot disturb a running
  service.
- `--offset <o>` seeks straight to offset `<o>` (zero-indexed).
- `--max-messages 1` prints one record's value and exits immediately instead of
  waiting forever for new records.

By default, `kafka-console-consumer.sh` prints only the record value. (When
debugging interactively, you can add `--property print.offset=true` or
`print.key=true` to see more fields, or use
`kafka-get-offsets.sh $CONN --topic "$TOPIC_SHIPMENTS" --time -1` for log ends
and `--time -2` for log starts.)

> [!WARNING]
> Never pass a live service's `--group` to `kafka-console-consumer.sh` just to
> peek at messages: it joins that group, triggers a rebalance, and commits
> offsets as it reads — silently advancing the real service's position.

## Common traps

- **Omitting `$CONN` (`--command-config`).** Without the properties file, the
  CLI cannot authenticate to the cluster and hangs retrying until it times out
  with a vague connection error.
- **Off-by-one offset counting.** Offsets start at `0`, so offset `7` is the
  eighth record in the partition. Passing `--from-beginning --max-messages 1`
  reads offset `0` (or the log start), not offset `7`.
- **Forgetting `--max-messages 1`.** Without a message limit,
  `kafka-console-consumer.sh` stays open waiting for future records until your
  script times out.

## Try it

The lab seeded `shipments` with 60 records (20 per partition, with random
`ship-NNNNN` values) and committed offsets for `tracker`. Complete the two
`TODO` lines in `starter.sh`:

1. Capture the output of `kafka-consumer-groups.sh` describing `$GROUP_TRACKER`
   into `DESCRIBE` (the `awk` line below it parses the partition and lag
   columns into JSON automatically).
2. Capture the exact value of the record at **partition 1, offset 7** into
   `VALUE` using `kafka-console-consumer.sh`.

### What to look for

Your script should print the `kafka-consumer-groups.sh` table, a JSON `lag`
object whose three partition lags add up to `40`, and a JSON `value` object
containing a string of the form `ship-NNNNN`.
