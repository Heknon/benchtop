---
title: Creating topics from code
summary: Create a topic with explicit partitions, replication and retention, safely enough to run on every deploy.
kind: code
stage: happy
minutes: 8
concepts: [admin-api, partition-count]
assumes: [Your first records]
sources:
  - target/confluent_kafka-2.16.2/src/confluent_kafka/admin/__init__.py
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#RETENTION_MS_CONFIG
kafka:
  topics:
    - {name: invoices, create: false}
runtime:
  timeout: 40
  restarts: 1
hints:
  - The lab runs your script twice, like two deploys. Read what the second run printed, and the topic's description in the run's panel.
  - "`NewTopic` has a default for every setting it is not given; the broker fills those in. Compare the topic you got with the one you asked for."
  - "`create_topics` returns a future per topic. What happens to an error nobody calls `result()` on?"
checks:
  - id: exists
    type: topic
    title: "`invoices` exists"
    topic: invoices
    pass: "`invoices` exists."
  - id: partitions
    type: topic
    title: "`invoices` has 6 partitions, each with 3 replicas"
    topic: invoices
    partitions: 6
    replication: 3
    pass: "`invoices` has 6 partitions with 3 replicas each."
  - id: retention
    type: topic
    title: "`invoices` keeps records for three days"
    topic: invoices
    config: {retention.ms: "259200000"}
    pass: "`invoices` has `retention.ms=259200000`, three days."
  - id: rerun
    type: exit
    title: A second run of the script succeeds
    pass: Both runs finished cleanly; the second found the topic already there.
---

A service that writes to `invoices` works fine on your laptop, where Kafka
quietly creates missing topics on first use. Then it ships to staging — and
suddenly `invoices` appears with 1 partition and a 7-day retention window, the
broker's defaults, because nobody explicitly configured it.

Topics are shared infrastructure resources, just like database tables. Their
shape — parallelism, durability, and how long data lives — should be declared
in code and created deliberately, not left to whichever broker default happens
to be configured.

### Three decisions at topic creation

When you create a topic, three settings define its contract with producers and
consumers:

- **Partitions (`num_partitions`):** The unit of parallelism and ordering. A
  consumer group can have at most one active member per partition, so this caps
  how far a service can scale. Because adding partitions later remaps keys,
  choose the count up front.
- **Replication factor (`replication_factor`):** How many brokers store a full
  copy of each partition. This lab runs 3 brokers; a replication factor of 3 is
  the standard production choice so a single broker failure loses nothing.
- **Topic configs (`config`):** Overrides for broker defaults, such as
  `retention.ms` — how long the cluster keeps records before deleting old
  segments, whether anyone read them or not. Think of `retention.ms` as an SLA
  for how long a consumer can stay offline without losing data. Config values
  are always strings (for example, `"259200000"` for 3 days in milliseconds).

### Creating topics safely on every deploy

In Python, you manage topics with `AdminClient` and `NewTopic`:

```python
from confluent_kafka import KafkaError, KafkaException
from confluent_kafka.admin import AdminClient, NewTopic

admin = AdminClient(kafkalab.client_config())
spec = NewTopic(
    TOPIC,
    num_partitions=6,
    replication_factor=3,
    config={"retention.ms": "259200000"},
)
futures = admin.create_topics([spec])
futures[TOPIC].result(30)
```

Walking through what happens:

- `NewTopic(...)` describes the topic you want. Any parameter you omit
  (`num_partitions=-1`, `replication_factor=-1`) tells the broker to substitute
  its own default.
- `admin.create_topics([spec])` sends the request asynchronously and returns a
  dict mapping each topic name to a `Future`.
- `futures[TOPIC].result(30)` waits up to 30 seconds for the broker's reply. If
  the broker refuses, `result()` raises a `KafkaException`.

Because setup scripts run on **every deploy**, your code must be idempotent:

```text
deploy 1: create_topics -> created              -> OK
deploy 2: create_topics -> TOPIC_ALREADY_EXISTS -> OK
real err: create_topics -> AUTHORIZATION_FAILED -> raise!
```

On a repeat run, the broker replies with error code `TOPIC_ALREADY_EXISTS`.
Catch `KafkaException`, inspect `e.args[0].code() == KafkaError.TOPIC_ALREADY_EXISTS`,
and treat *only* that specific error as success while re-raising anything else.

> [!NOTE]
> `create_topics()` does not modify an existing topic's partition count or
> configs — it simply returns `TOPIC_ALREADY_EXISTS`. That is why getting the
> initial spec right matters on deploy 1.

## Common traps

- **Not calling `.result()` on the future.** `create_topics()` returns before
  the request even reaches the broker. Exiting without calling `.result()` can
  terminate the script mid-flight and silently swallow broker errors. Keep a
  reference to `admin` too — garbage-collecting the `AdminClient` cancels
  in-flight futures.
- **Omitting `num_partitions` or `replication_factor`.** `NewTopic(TOPIC)` with
  no sizing arguments succeeds without warning, silently giving you the
  broker's defaults instead of what your service needs.
- **Catching every `KafkaException` blindly.** Treating *all* errors as
  "already exists" hides real deployment failures like bad credentials,
  authorization errors, or asking for a replication factor larger than the
  cluster.

## Try it

Update `starter.py` so it creates `invoices` with **6 partitions**,
**replication factor 3**, and **`retention.ms` set to 3 days** (`259200000` ms).
The lab runs your script twice in a row (simulating two deploys); both runs
must exit cleanly.

### What to look for

The first run creates `invoices`, and the second recognizes that it already
exists without crashing. In the run's panel, `invoices` should show 6
partitions with 3 replicas each, leaders spread across the 3 brokers, and
`retention.ms` set to `259200000`.
