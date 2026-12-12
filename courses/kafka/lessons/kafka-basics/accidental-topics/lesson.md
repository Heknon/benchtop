---
title: The topic nobody meant to create
summary: Make a consumer refuse to start on a missing topic without creating it on the way.
kind: code
stage: failure
minutes: 6
concepts: [admin-api]
assumes: [Creating topics from code]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#ALLOW_AUTO_CREATE_TOPICS_CONFIG
kafka:
  topics:
    - name: orders-created
      partitions: 3
      seed: {count: 10, key: "order-{i}", value: "order-{i}"}
  groups: [notifier]
  env: {NOTIFY_TOPIC: order-created}
runtime:
  timeout: 30
hints:
  - Look at the topic list in the run's panel after the starter ran. Which topic is new, and which line of the program asked about it?
  - A metadata request that names a topic is also a request to create it, when the client allows that. Which Admin API call reads a topic's description without that side effect?
checks:
  - id: no-stray
    type: topic
    title: The run creates no topic
    only: [orders-created]
    pass: "The only topic under your run's prefix is `orders-created`: nothing was created by accident."
  - id: fails-fast
    type: exit
    title: The program refuses to start, quickly and with a non-zero exit code
    nonzero: true
    within_s: 15
    pass: The program stopped with a non-zero exit code within seconds, naming the missing topic.
---

The notifier should read `orders-created`. Its deployment says `order-created`,
one letter short. The service starts, reports healthy, and sends no email for
a week. When someone finally looks, there is an empty topic called
`order-created` in the cluster, with one partition and default retention, and
the producer's records are all in the other one.

The empty topic was created by the cluster on request. Brokers have
`auto.create.topics.enable=true` by default (this lab too), so a **metadata
request** that names an unknown topic, and allows auto-creation, creates it with
the broker's defaults. Whether a request allows it depends on the client:

| Client | Allows auto-creation by default |
|---|---|
| librdkafka producer, and `list_topics(topic)` on a `Producer` or `AdminClient` | yes |
| librdkafka consumer (`allow.auto.create.topics`) | no |
| Java consumer (`allow.auto.create.topics` in `ConsumerConfig`) | yes |

On this lab, a Java consumer subscribed to a missing topic created it; a Python consumer reported `UNKNOWN_TOPIC_OR_PART` and created nothing.
But a Python program that "checks whether the topic exists" with
`admin.list_topics(name)` creates the very topic it checks for, then finds it.

A misconfigured topic name is a deployment bug, and the program cannot fix it.
What it can do is **fail fast**: refuse to start, exit non-zero, and say which
topic is missing, so the deploy fails where someone is watching. The check must
be one that only reads:

```python
admin.describe_topics(TopicCollection([TOPIC]))[TOPIC].result(10)
```

`describe_topics` asks for the topic's description with auto-creation
disallowed, so it creates nothing; for a missing topic its future raises a `KafkaException` with
`UNKNOWN_TOPIC_OR_PART`. Listing all topics with `admin.list_topics()` (no
name) and looking for yours is also safe.

## Common traps

- **A check that creates.** `list_topics(TOPIC)` on an `AdminClient` or a
  `Producer` sends a metadata request for that name with auto-creation allowed.
- **Ignoring the consumer's errors.** A loop that skips every `msg.error()`
  polls a missing topic forever and looks healthy. `UNKNOWN_TOPIC_OR_PART` on a
  subscribed topic will not go away by itself.
- **Turning auto-creation off only in the client.** It also has to be off on
  the cluster (`auto.create.topics.enable=false`) to protect you from every
  other client. That is the operators' call; your code should not depend on it.

## Try it

The starter checks whether its topic exists before consuming. Run it, then look
at the topic list. Change the check so that a missing topic stops the program
with a non-zero exit code and creates nothing.

### What to look for

The program prints why it will not start and exits within a couple of seconds.
The run's panel lists only `orders-created`.
