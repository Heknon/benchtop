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

Your team owns `order-updates`: every status change to an order lands there as JSON,
keyed by `order_id`. The finance team wants a clean topic of paid orders only, and for
compliance reasons the `card_last4` field added during payment must never leave your
boundary.

You could write a plain Kafka consumer that polls records, parses JSON, filters,
produces to `paid-orders`, and carefully commits offsets. **Kafka Streams** replaces
that boilerplate with a declarative pipeline. It is not a separate processing cluster
you have to deploy and manage—it is a regular Java library embedded inside your own
application process. You describe *what* transformations to run, and the library
handles the consumer loop, partition assignment, producing, and offset commits for you.

```text
order-updates          filter   mapValues
o-1 {status:paid,...} -> keep -> {order_id,tenant,amount}
o-2 {status:created}  -> drop              |
                                           v
                                paid-orders: o-1 {...}
```

## Building a topology

A **topology** is the directed graph of processing nodes between your input topics and
output topics. You declare it with a `StreamsBuilder`:

```java
StreamsBuilder builder = new StreamsBuilder();
builder.stream(
        System.getenv("TOPIC_ORDER_UPDATES"),
        Consumed.with(Serdes.String(), Serdes.String()))
    .filter((orderId, value) -> ...)
    .mapValues(value -> ...)
    .to(
        System.getenv("TOPIC_PAID_ORDERS"),
        Produced.with(Serdes.String(), Serdes.String()));
```

`builder.stream(...)` creates a `KStream`—an unbounded sequence of independent
key-value events where every record is a fact that happened. Each operator returns a
new `KStream` wired downstream of the previous one:

- `filter((key, value) -> ...)` keeps only records where the predicate returns `true`
  and silently drops the rest.
- `mapValues(value -> ...)` transforms the value while guaranteeing the record's key
  stays untouched. Because the key does not change, the record stays on its current
  partition.
- `map(...)` and `selectKey(...)` allow changing the key. Changing a key means the
  record may now belong to a different partition—which triggers extra network traffic
  as soon as you group or join later. Prefer `mapValues` whenever the key stays the
  same.
- `to(topic, Produced.with(...))` writes the resulting stream to a Kafka topic.

`Consumed.with` and `Produced.with` specify the **serdes** (serializer + deserializer
pairs) used to turn raw bytes from Kafka into Java objects and back. Here both keys
and values are plain strings, and the app parses JSON using Jackson.

> [!NOTE]
> Kafka Streams scales horizontally the same way plain consumer groups do: start a
> second copy of your Java app with the same `application.id`, and Kafka automatically
> splits the input partitions between both instances.

## Turning a topology into a running app

Calling `builder.build()` freezes your graph into an immutable `Topology`. Passing it
to `new KafkaStreams(topology, props)` wires it to your cluster. Two settings are
mandatory:

- `application.id` uniquely identifies the app. Kafka Streams uses it as the consumer
  group ID and as the prefix for any internal topics it creates. In this lab it must
  start with your run prefix: `System.getenv("KAFKA_PREFIX") + "app"`.
- `bootstrap.servers` (loaded from `client.properties` alongside your credentials)
  tells the client where to find the cluster.

`state.dir` sets the local directory for any on-disk state; the starter points it at a
`state` folder in the working directory. Calling `app.start()` returns immediately and
spawns background **stream threads** that do the actual polling and processing. A
production service runs until a shutdown hook fires; here the program sleeps for 15
seconds and calls `app.close(...)`, which flushes pending records, commits offsets,
and leaves the group cleanly. The state listener logs every lifecycle transition
(`CREATED` -> `REBALANCING` -> `RUNNING` -> `PENDING_SHUTDOWN` -> `NOT_RUNNING`).

## Common traps

- **Matching on raw JSON text.** Checking `value.contains("paid")` also matches
  `"status":"unpaid"`, silently leaking unpaid orders into finance's topic. Always
  parse the JSON and compare the `status` field directly (the starter provides a
  `status(value)` helper).
- **Changing or dropping the key with `map`.** Downstream readers of `paid-orders`
  expect records keyed by `order_id` so updates for the same order land on the same
  partition. Using `mapValues` preserves the key automatically.
- **Denylisting fields instead of allowlisting.** Copying the input JSON and deleting
  `card_last4` works today, but if an upstream service adds `billing_zip` or
  `card_token` next month, it leaks straight to finance. Construct a fresh object with
  only the fields you intend to publish (as `publicView(value)` does).

## Try it

`order-updates` is pre-seeded with 40 updates. Replace the `TODO` in `App.java`: keep
only updates whose `status` is `"paid"`, transform each value with `publicView(value)`,
and write the result to `paid-orders` with the original `order_id` key intact.

### What to look for

Watch the state transitions in stdout (`CREATED` through `RUNNING` and clean shutdown)
and inspect `paid-orders` in the cluster view: you should see 15 paid orders, spread
across all three partitions by `order_id`, with no `card_last4` field on any record.
Startup takes a few seconds while Java compiles `App.java` and the app joins its
consumer group before the first record flows.

