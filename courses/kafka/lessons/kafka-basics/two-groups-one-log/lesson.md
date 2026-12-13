---
title: Two groups, one log
summary: Two services read the same topic in full, each through its own consumer group.
kind: code
stage: happy
minutes: 7
concepts: [log-model, consumer-groups]
assumes: [Your first records]
sources:
  - target/kafka-4.3.2-src/storage/src/main/java/org/apache/kafka/storage/internals/log/UnifiedLog.java
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#GROUP_ID_CONFIG
kafka:
  topics:
    - name: orders
      partitions: 3
      seed: {count: 30, key: "order-{i}", value: "order-{i}"}
  groups: [billing, shipping]
runtime:
  timeout: 40
hints:
  - Look at the line each service prints at the end. How many records did the second one read, and why would it have nothing left?
  - A consumer group's position is stored per `group.id`. What position does the second service start from when it uses the first one's group?
checks:
  - id: billing
    type: output
    title: billing printed each of the 30 orders once
    lines: 30
    line_regex: "^billing order-\\d+$"
    unique_lines: "^billing (order-\\d+)$"
    pass: billing printed all 30 orders, each once.
  - id: shipping
    type: output
    title: shipping printed each of the 30 orders once
    lines: 30
    line_regex: "^shipping order-\\d+$"
    unique_lines: "^shipping (order-\\d+)$"
    pass: shipping printed all 30 orders, each once.
  - id: billing-committed
    type: group
    title: "`billing` committed the log end of every partition"
    group: billing
    committed: end
    pass: "`billing` committed the log end on all 3 partitions of `orders`."
  - id: shipping-committed
    type: group
    title: "`shipping` committed the log end of every partition"
    group: shipping
    committed: end
    pass: "`shipping` committed the log end on all 3 partitions of `orders`, on its own."
  - id: still-there
    type: records
    title: "`orders` still holds all 30 records after both read it"
    topic: orders
    count: 30
    pass: "`orders` still holds all 30 records: reading removed nothing."
---

When a customer places an order, two independent services need to react:
**billing** must charge the card, and **shipping** must pack the box. If you
are used to a traditional work queue (like RabbitMQ or SQS), putting both
services on the same queue fails immediately: the moment billing pops an order
off the queue, that message is gone, so shipping never sees it. To give both
services every order, you would have to duplicate the queue.

Kafka works differently because a topic is a **durable log on disk**, not a
destructive queue. Reading a record never removes it. For each partition, the
broker tracks two boundaries:

- The **log start offset**: the oldest record still stored on disk.
- The **log end offset**: the slot where the next record will be appended.

Records leave a topic only when **retention** (age or size limits) trims the
oldest segments — never because a consumer read them.

### Independent bookmarks via consumer groups

What *does* move when you read is the reader's bookmark. A **consumer group**
is a logical reader identified by `group.id`. For every partition it reads, the
group stores a **committed offset** on the broker: the offset of the *next*
record it wants to read.

```text
orders p0: [0][1][2][3][4][5][6][7][8][9]  log end: 10
                         ^               ^
              shipping: 4       billing: 7
```

Because each `group.id` maintains its own committed offsets, two groups reading
the same topic never interfere with each other:

- **Across groups (fan-out):** Every group sees the entire topic from start to
  finish. Billing and shipping each get all 30 orders.
- **Within one group (scaling out):** Kafka divides the topic's partitions
  among the running members of that group, so each record is processed by only
  one member. If `billing` runs 3 instances on a 3-partition topic, each
  instance handles 1 partition.

> [!TIP]
> Rule of thumb: give every independent service or feature its own `group.id`,
> and add more instances *inside* that group when a single instance cannot keep
> up.

### How the starter reads and commits

Look at the consumer setup in `starter.py`:

```python
consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group(group),
    auto_offset_reset="earliest",
    enable_auto_commit=False,
))
```

- `group_id=kafkalab.group(group)` identifies which consumer group this
  instance belongs to — and therefore which set of committed offsets it loads
  and updates.
- `auto_offset_reset="earliest"` applies *only* when that `group.id` has no
  committed offset yet, telling it to start from the beginning of the log
  instead of skipping the 30 orders already there.
- `enable_auto_commit=False` turns off background offset commits so the script
  commits explicitly with `consumer.commit(asynchronous=False)` right after
  finishing the loop.

## Common traps

- **Reusing a `group.id` across two different services.** The second service
  joins the first service's group instead of getting its own bookmark. If they
  run sequentially, the second service starts at the offsets the first already
  committed and reads zero records. If they run concurrently, Kafka splits the
  partitions between them and each service silently misses roughly half the
  orders.
- **Assuming data disappeared after being read.** When a consumer returns zero
  records, the messages are almost always still in the topic. Check the group's
  committed offsets rather than assuming another consumer deleted the data.
- **Forgetting `auto.offset.reset` on a brand-new group.** Even with its own
  `group.id`, a new group using the default `latest` starts at the log end and
  skips every record written before it subscribed.

## Try it

The lab has pre-populated `orders` (3 partitions) with 30 records. Right now,
`starter.py` runs `billing` and then `shipping`, but `shipping` reads nothing.
Fix the starter so that both `billing` and `shipping` read all 30 orders and
commit their own positions.

### What to look for

Both services should print all 30 orders and end with `read 30 records`. In the
run's panel, you should see two separate consumer groups on `orders` — each
committed to the end of all 3 partitions — while `orders` itself still holds
all 30 records with log start at `0`.
