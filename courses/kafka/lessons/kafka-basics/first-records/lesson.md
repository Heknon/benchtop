---
title: Your first records
summary: Write twenty records to a topic and read every one of them back.
kind: code
stage: happy
minutes: 8
concepts: [log-model, cli-tools]
assumes: [Python basics]
sources:
  - target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi
  - target/kafka_2.13-4.3.2/bin/kafka-console-consumer.sh
kafka:
  topics:
    - {name: greetings, partitions: 3}
  groups: [reader]
runtime:
  timeout: 30
hints:
  - The producer only queues records; something has to wait until the broker has them.
  - A consumer reads nothing it is not subscribed to, and a new group starts at the end of the log unless told otherwise.
checks:
  - id: written
    type: records
    title: "`greetings` holds the twenty records"
    topic: greetings
    count: 20
  - id: read
    type: records
    title: Your consumer printed every record on the topic
    topic: greetings
    in_output: true
    pass: Your consumer printed every record on `greetings`, all 20 of them.
  - id: clean
    type: exit
    title: The program exits cleanly
---

Imagine a checkout service that needs to tell other services whenever an event
happens — a new user signed up, a payment cleared, or here, a simple greeting
arrived. If the checkout service calls each downstream service directly over
HTTP, one slow or crashed receiver blocks the sender, and any events sent while
a receiver is down are lost unless you build your own retry queue.

Kafka solves this by placing a durable, append-only **log** between the sender
and the receiver. A **broker** is a Kafka server (and a **cluster** is a group
of brokers working together). Inside the cluster, events are organized into
named logs called **topics**. A program that appends records to a topic is a
**producer**; a program that reads them back is a **consumer**. Because they
communicate only through the log, they never need to be online at the same time.

```text
producer --> [local queue] --batch--> topic: greetings
                                      [0][1][2][3]...
                                      offset 0, 1, 2, 3
                                          |
                                    read by offset
                                          v
                                      consumer
```

Every **record** you write carries an optional **key**, a **value** (raw bytes),
and — once the broker stores it — an **offset**: its sequential slot number in
the log (`0`, `1`, `2`, and so on). Reading a record does not delete it. A
consumer simply tracks which offset it wants next, so another consumer can read
the exact same records independently from the start.

Under the hood, a topic is split into one or more ordered lanes called
**partitions**. Each partition has its own offset sequence starting at 0. Your
`greetings` topic in this lab has 3 partitions, which means Kafka keeps records
in order *within* each partition, not across the whole topic.

### Writing records with a producer

In Python, `confluent-kafka` wraps Kafka's C client (`librdkafka`):

```python
from confluent_kafka import Producer
import kafkalab

producer = Producer(kafkalab.client_config())
producer.produce(kafkalab.topic("greetings"), key="1", value="hello")
producer.flush(10)
```

Walking through each line:

- `kafkalab.client_config()` returns a settings dict with the cluster's
  **bootstrap servers** (the initial broker addresses the client connects to)
  and your run's credentials.
- `kafkalab.topic("greetings")` returns the topic name scoped to your lab run.
- `producer.produce(...)` does **not** wait for the network. It copies the
  record into a local in-memory queue so a background thread can group records
  into batches and send them efficiently.
- `producer.flush(10)` blocks for up to 10 seconds until every queued record
  has been sent and acknowledged by the broker.

> [!NOTE]
> `produce()` is asynchronous by design: returning from `produce()` only means
> the record entered the local queue, never that the broker received it. Always
> `flush()` before exiting a short-lived script.

### Reading records with a consumer

Look at the consumer already written in `starter.py`:

```python
consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("reader"),
    auto_offset_reset="earliest",
))
consumer.subscribe([TOPIC])
```

- `group_id` places this consumer in a named **consumer group** (`reader`).
  Kafka tracks read progress per group, so if this consumer restarts later, it
  knows where it left off.
- `auto_offset_reset="earliest"` tells a brand-new group (one with no saved
  position yet) to start from the oldest record in each partition.
- `consumer.subscribe([TOPIC])` registers interest in `greetings`. Joining the
  group and getting assigned partitions happens when you start calling
  `consumer.poll(1.0)`.
- `poll(1.0)` waits up to 1 second for the next record and returns either a
  message object (whose bytes you decode with `msg.value().decode()`) or `None`
  if nothing arrived in that second.
- `consumer.close()` leaves the group cleanly so the broker does not wait for a
  timeout.

## Common traps

- **Exiting before records leave the queue.** Because `produce()` only buffers
  locally, a script that finishes without calling `flush()` can exit cleanly
  while every record is still sitting in memory — leaving the topic empty with
  no error raised.
- **Starting a new group at the end of the log.** By default,
  `auto.offset.reset` is `latest`. A brand-new group with `latest` ignores
  records that were already written before it joined and waits forever for new
  ones. The starter sets `earliest` so it reads the records you just produced.
- **Breaking out of the poll loop on the first `None`.** Joining a consumer
  group and receiving a partition assignment can take a second or two, during
  which `poll()` returns `None`. Stopping on the first `None` quits before
  reading a single record; keep polling until you have the records you expect
  or a deadline expires.

## Try it

The starter's consumer is already complete and waits for 20 records. Update the
producer section so it writes twenty records — `greeting 0` through
`greeting 19` — and ensures all twenty reach the broker before the consumer
reads them.

### What to look for

You should see twenty lines of `greeting 0` through `greeting 19` in the
output. Notice that they may not print in strict `0..19` order: `greetings` has
3 partitions, and Kafka only guarantees order within a single partition. Open
the run's panel to see how your 20 records were distributed across the three
partitions and what each partition's end offset is.
