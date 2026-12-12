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

A service that writes to `invoices` works on your laptop, where Kafka creates
topics on first use. In staging the topic shows up with one partition and a
week of retention, the broker's defaults, because nobody decided otherwise.
Topics are resources, like database tables: their shape should be written down
and created on purpose.

Three settings matter at creation time:

- **Partitions**: the unit of parallelism and ordering. A group can have at
  most one active member per partition, so this caps how far a consumer can
  scale. Adding partitions later remaps keys, so pick it up front.
- **Replication factor**: how many brokers keep a copy. This lab has three
  brokers; 3 is the usual production value.
- **Configs** such as `retention.ms`: how long records are kept before old
  segments are deleted, whether anyone read them or not. `TopicConfig`
  documents it as "an SLA on how soon consumers must read their data".

```python
admin = AdminClient(kafkalab.client_config())
spec = NewTopic(TOPIC, num_partitions=6, replication_factor=3,
                config={"retention.ms": "259200000"})
futures = admin.create_topics([spec])
futures[TOPIC].result(30)
```

`AdminClient.create_topics` returns a dict of futures, one per topic, and the
request is still in flight when it returns. `result()` blocks until the broker
answers and raises a `KafkaException` if it refused. Config values are strings.
Anything `NewTopic` is not given (`num_partitions=-1`,
`replication_factor=-1`) means "use the broker's default".

Creation code runs on every deploy, so it must cope with the topic already
existing. The broker answers that with the error code `TOPIC_ALREADY_EXISTS`,
which you can check on the exception: `e.args[0].code()`.

## Common traps

- **Not waiting.** A script that calls `create_topics` and exits can finish
  before the request is sent, and any refusal is lost with the unread future.
  Keep a reference to the `AdminClient` too: one that is garbage-collected
  cancels its futures.
- **Leaving settings to the broker.** Partition count, replication and
  retention silently become whatever the cluster defaults to.
- **Failing the second deploy.** Raising on `TOPIC_ALREADY_EXISTS` makes the
  script work exactly once. Swallowing every error instead hides real ones,
  such as an authorization failure.

## Try it

Create `invoices` with 6 partitions, replication factor 3 and `retention.ms`
of three days (259200000 ms). The lab runs your script twice; both runs must
exit 0.

### What to look for

The first run reports that it created the topic and the second that it
already exists. The run's panel lists `invoices` with six partitions, each led
by one of the three brokers.
