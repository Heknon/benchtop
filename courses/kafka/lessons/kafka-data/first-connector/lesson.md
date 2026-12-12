---
title: Your first connector
summary: Copy a legacy system's export file into a topic with a FileStreamSource connector, configured as JSON.
kind: config
stage: happy
minutes: 8
concepts: [connect-basics]
assumes: [Your first records]
sources:
  - target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/ConnectorConfig.java
  - target/kafka_2.13-4.3.2/bin/connect-distributed.sh
kafka:
  connector: legacy-import
  check_wait_s: 15
  topics:
    - {name: legacy-orders, partitions: 1}
  files:
    legacy-orders.txt: |
      {"seq":0,"order_id":"o-8001","amount_cents":11111}
      {"seq":1,"order_id":"o-8002","amount_cents":5443}
      {"seq":2,"order_id":"o-8003","amount_cents":13437}
      {"seq":3,"order_id":"o-8004","amount_cents":21829}
      {"seq":4,"order_id":"o-8005","amount_cents":2082}
      {"seq":5,"order_id":"o-8006","amount_cents":2873}
      {"seq":6,"order_id":"o-8007","amount_cents":18059}
      {"seq":7,"order_id":"o-8008","amount_cents":3584}
      {"seq":8,"order_id":"o-8009","amount_cents":12482}
      {"seq":9,"order_id":"o-8010","amount_cents":19596}
      {"seq":10,"order_id":"o-8011","amount_cents":2400}
      {"seq":11,"order_id":"o-8012","amount_cents":17127}
runtime:
  timeout: 30
hints:
  - Read the worker's answer in the run's output. Which setting does it say is missing?
  - "`FileStreamSourceConnector` takes a `file` to read and a `topic` to write. The worker's own defaults decide everything else, converters included."
  - Compare one record in the run's panel with the matching line of `legacy-orders.txt`. Is it the same text?
checks:
  - id: running
    type: connector
    title: "`legacy-import` and its task are RUNNING"
    state: RUNNING
    wait_s: 10
    pass: "`legacy-import` and its 1 task are RUNNING."
  - id: copied
    type: records
    title: "`legacy-orders` holds the file's twelve lines"
    topic: legacy-orders
    count: 12
    pass: "`legacy-orders` holds the file's 12 lines."
  - id: verbatim
    type: records
    title: Each record is the line as the file has it
    topic: legacy-orders
    fields: {order_id: "~^o-\\d+$"}
    fail: "The records on `legacy-orders` are not the file's lines as written: the value is not the line's JSON object."
    pass: Each of the 12 values is the line itself.
  - id: inorder
    type: records
    title: The lines are in file order
    topic: legacy-orders
    ordered_by: seq
    pass: The 12 lines are in the order of the file.
---

The warehouse team wants the nightly export of a legacy order system on a topic. The
first instinct is a small Python script that tails the file and produces each line.
Then the script needs to remember how far it got across restarts, retry when Kafka
is unavailable, run somewhere, and be monitored. Every team that moves data in or out
of Kafka writes that script once.

**Kafka Connect** is that script, written once. A Connect **worker** is a JVM service
(`bin/connect-distributed.sh` starts one) that runs **connectors**: plugins that copy
data between Kafka and something else. A **source connector** reads an external
system and produces to topics; a **sink connector** consumes topics and writes
somewhere. Each connector splits its work into **tasks**, the threads that move the
records. The worker stores the source's position (here, the byte offset in the file)
in a Kafka topic, so a restart resumes where it stopped.

```text
 legacy-orders.txt --> [ worker: legacy-import, task 0 ] --> legacy-orders
                          source offsets in _connect-offsets
```

You do not deploy code to configure one. A connector is a JSON document sent to the
worker's REST API, `PUT /connectors/<name>/config`, and the worker validates it,
starts the tasks and reports their state at `/connectors/<name>/status`:

```json
{
  "connector.class": "org.apache.kafka.connect.file.FileStreamSourceConnector",
  "tasks.max": "1",
  "file": "legacy-orders.txt",
  "topic": "legacy-orders"
}
```

`connector.class` and `tasks.max` are common to every connector (`ConnectorConfig.java`
defines them); `file` and `topic` belong to this one.

A source connector produces Connect's internal records, a schema plus a value, and a
**converter** turns them into bytes for Kafka. If the connector config names none, the
worker's defaults apply, and this lab's worker, like the shipped
`connect-distributed.properties`, defaults to `JsonConverter`, which wraps every value
in a schema envelope. `StringConverter` writes the text as it is:

```json
"key.converter": "org.apache.kafka.connect.storage.StringConverter",
"value.converter": "org.apache.kafka.connect.storage.StringConverter"
```

In this lab the run submits your JSON for you. It prefixes the connector name, the
topic and the file with your run, and gives the connector your run's credentials.

## Common traps

- Leaving out `topic`: the worker refuses the config, and the error says which
  setting is missing.
- Leaving the converters to the worker. Your records arrive wrapped in an envelope
  you did not ask for, and every consumer has to unwrap it.
- More than one task for a file. FileStreamSource uses one task whatever
  `tasks.max` says; ordering across a topic's partitions is a separate question,
  which is why `legacy-orders` has one partition.

## Try it

The starter names only the connector class. Make it copy `legacy-orders.txt` into
`legacy-orders`, each line as the file has it.

### What to look for

The connector and its task RUNNING, and twelve records on the topic whose values read
exactly like the file's lines, in the same order.
