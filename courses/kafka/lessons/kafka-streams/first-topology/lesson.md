---
title: Your first topology
summary: Turn a stream of order updates into a stream of paid orders without card data, with a Kafka Streams app.
kind: code
stage: happy
minutes: 9
concepts: [streams-basics]
assumes: [Your first records]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/KStream.java
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#APPLICATION_ID_CONFIG
kafka:
  topics:
    - name: order-updates
      partitions: 3
      seed:
        count: 40
        key: "o-{i}"
        value:
          order_id: "o-{i}"
          tenant: "{['acme', 'globex', 'initech', 'hooli'][i % 4]}"
          status: "{['created', 'paid', 'shipped', 'unpaid'][i % 4] if i % 8 < 4 else ['paid', 'created', 'unpaid', 'paid'][i % 4]}"
          amount_cents: "{1000 + 37 * i}"
          card_last4: "{4000 + i}"
    - {name: paid-orders, partitions: 3}
runtime: {language: java, timeout: 60}
hints:
  - Each record on `order-updates` is a JSON object; the decision is made on its `status` field, not on the raw text.
  - "`KStream` has an operation that drops records and one that replaces only the value. Compare what each does to the key."
  - Look at the order ids on `paid-orders` next to the updates whose status is exactly `paid`.
checks:
  - id: only-paid
    type: compare
    title: "`paid-orders` holds exactly the paid orders"
    topic: order-updates
    where: {status: paid}
    field: order_id
    other: paid-orders
    fail: "The order ids on `paid-orders` are not exactly those of the updates whose `status` is `paid`."
    pass: "`paid-orders` holds the 15 paid orders, each once."
  - id: no-card
    type: records
    title: No card data leaves the app
    topic: paid-orders
    fields: {card_last4: null}
    fail: "Records on `paid-orders` still carry `card_last4`."
    pass: "None of the records on `paid-orders` carries `card_last4`."
  - id: shape
    type: records
    title: Each output record has the order id, tenant and amount, keyed by order id
    topic: paid-orders
    keyed: true
    fields: {key: "~^o-\\d+$", order_id: "~^o-\\d+$", tenant: "~^[a-z]+$", amount_cents: {gte: 1000}}
    pass: "Every record is keyed by its order id and carries `order_id`, `tenant` and `amount_cents`."
  - id: clean
    type: exit
    title: The app shuts down cleanly
---

Your team owns `order-updates`: every change to an order, as JSON, keyed by order id.
The finance team wants a topic of paid orders only, and they must not receive the card
digits that the payment step adds to every update. You could write a consumer that
polls, filters, produces and commits. Kafka Streams lets you describe that pipeline
instead, and runs the polling, producing and committing for you.

```text
order-updates            filter    mapValues
o-1 {status:paid,...} --> keep --> {order_id,tenant,amount}
o-2 {status:created}  --> drop                |
                                              v
                                   paid-orders: o-1 {...}
```

## A topology

A **topology** is the graph of processing steps between input and output topics. You
build it with a `StreamsBuilder`: `builder.stream(topic)` gives a `KStream`, an
unbounded sequence of key-value records, and each operation on it returns a new
`KStream`:

- `filter(predicate)` keeps the records for which the predicate is true.
- `mapValues(mapper)` replaces each value and keeps the key as it is.
- `map(mapper)` and `selectKey(mapper)` can change the key too. A new key means the
  record may belong on another partition, which matters as soon as you group or join.
- `to(topic)` writes the stream to a topic.

```java
StreamsBuilder builder = new StreamsBuilder();
builder.stream(System.getenv("TOPIC_ORDER_UPDATES"), Consumed.with(Serdes.String(), Serdes.String()))
       .filter((orderId, value) -> ...)
       .mapValues(value -> ...)
       .to(System.getenv("TOPIC_PAID_ORDERS"), Produced.with(Serdes.String(), Serdes.String()));
```

`Consumed.with` and `Produced.with` name the **serdes**: the serializer and
deserializer pair for keys and values. Here both are plain strings; the program
parses the JSON itself with Jackson.

## Running it

`new KafkaStreams(builder.build(), props)` turns the topology into a running
application. Two settings are required:

- `application.id` names the application. It is the consumer group id and the prefix
  of every internal topic the app creates. On this lab it must start with your run's
  prefix: `System.getenv("KAFKA_PREFIX") + "app"`.
- `bootstrap.servers`, which comes from `client.properties` with your run's
  credentials.

`state.dir` is where local state lives; the starter points it at the run's working
directory. `start()` returns at once and the work happens on stream threads. A real
service runs until it is stopped; this one sleeps 15 seconds and then calls `close()`,
which commits what it processed and leaves the group. The state listener prints each
transition, from `CREATED` through `REBALANCING` to `RUNNING`.

## Common traps

- Matching on the raw JSON text. `value.contains("paid")` is also true for
  `"status":"unpaid"`.
- Rebuilding the record with `map` and a new or null key. The consumers of
  `paid-orders` expect the order id as the key, as on the input.
- Copying the whole update and removing fields one by one. A field added upstream next
  month then leaks. Build the output from the fields you mean to publish.

## Try it

`order-updates` holds 40 updates. Replace the `TODO` in the starter: keep the updates
whose `status` is `paid`, and turn each into `publicView(value)` before it goes to
`paid-orders`.

### What to look for

The four state transitions in the output, and 15 records on `paid-orders` in the run's
cluster view, spread over its three partitions by key. Startup takes a few seconds
of the run: the JVM compiles `App.java` and the app joins its group before the first
record moves.
