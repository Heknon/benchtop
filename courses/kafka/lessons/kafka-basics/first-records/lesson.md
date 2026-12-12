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

A Kafka topic is a log: an append-only sequence of records that the cluster keeps
whether or not anyone has read them yet. A producer appends records and a consumer
reads them by position, so writing and reading are separate programs that never
talk to each other.

```text
producer --append--> greetings --read--> consumer
                     [0][1][2][3]...
            offsets:  0  1  2  3
```

Every record has a key (optional), a value (bytes) and, once written, an **offset**:
its position in the log. Reading does not remove anything. A consumer remembers
how far it got, and another consumer can start again from the beginning.

The Python client, `confluent-kafka`, wraps librdkafka. `Producer.produce()` does
not send anything by itself: it puts the record in a local queue that a background
thread sends in batches. `flush()` waits until every queued record has been
acknowledged by the broker.

```python
from confluent_kafka import Producer
import kafkalab

producer = Producer(kafkalab.client_config())
producer.produce(kafkalab.topic("greetings"), key="1", value="hello")
producer.flush(10)
```

`kafkalab.client_config()` returns the lab's bootstrap servers and your run's
credentials; `kafkalab.topic("greetings")` is your run's copy of the topic. A
consumer joins a **consumer group** (`group.id`) and subscribes to topics;
`poll()` returns one record at a time, or `None` when nothing arrived in time.

## Common traps

- **Exiting before the records leave.** `produce()` returns as soon as the record
  is in the local queue. A script that ends right after it can exit with every
  record still queued; the topic then holds nothing, with no error printed.
- **A new group that starts at the end.** A consumer group with no committed
  position starts at `auto.offset.reset`, which is `latest` by default: it waits
  for records written after it joined and prints none of the twenty already
  there. The starter sets `earliest` for that reason.
- **Reading one record and stopping.** `poll()` returns one record or `None`. A
  loop that stops at the first `None` can quit while the group is still being
  joined; poll until you have what you expect or a deadline passes.

## Try it

The starter's consumer is complete. Make the producer write twenty records,
`greeting 0` to `greeting 19`, so that the consumer prints all of them.

### What to look for

Twenty lines of `greeting N` in the output, possibly in a different order than you
wrote them: your topic has three partitions, and order is only kept within one.
The run's panel shows the topic's offsets per partition.
