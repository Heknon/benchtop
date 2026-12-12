---
title: Message properties and headers
summary: Give every message an id, a content type, a timestamp and the headers consumers need.
kind: code
minutes: 5
sources:
- "target/plugins/rabbit-3.13.7/ebin/mc_amqpl.beam"
concepts: [message-properties]
assumes: [Your first message]
runtime: {timeout: 20}
broker:
  setup:
    queues:
    - {name: orders}
checks:
- id: count
  type: messages
  title: "`orders` holds the 5 orders"
  queue: orders
  count: {min: 5, max: 5}
- id: message-id
  type: messages
  title: Each has a `message_id` like `ord-1` ... `ord-5`
  queue: orders
  where: {properties: {message_id: "~^ord-[1-5]$"}}
  count: {min: 5}
  hint: "Set `message_id=f\"ord-{n}\"` in `pika.BasicProperties`. Consumers use it to spot duplicates."
- id: content-type
  type: messages
  title: Each says its body is JSON
  queue: orders
  where: {properties: {content_type: application/json}}
  count: {min: 5}
  hint: "`content_type='application/json'`."
- id: timestamp
  type: messages
  title: Each carries the time it was published
  queue: orders
  where: {properties: {timestamp: {gt: 1700000000}}}
  count: {min: 5}
  hint: "`timestamp=int(time.time())`: AMQP timestamps are whole seconds since the epoch."
- id: tenant
  type: messages
  title: "Each has a `tenant` header with the order's tenant"
  queue: orders
  where: {headers: {tenant: "~^(shop-eu|shop-us)$"}}
  count: {min: 5}
  hint: "`headers={'tenant': order['tenant']}`."
- id: persistent
  type: messages
  title: Each is persistent (`delivery_mode` 2)
  queue: orders
  where: {properties: {delivery_mode: 2}}
  count: {min: 5}
  hint: "`delivery_mode=pika.DeliveryMode.Persistent` (or 2)."
hints:
- "Build one `pika.BasicProperties(...)` per message and pass it as `properties=` to `basic_publish`."
- "`message_id`, `content_type`, `timestamp` and `delivery_mode` are fields of `BasicProperties`; anything else goes in `headers`."
---

To RabbitMQ, a message body is just opaque bytes—the broker never parses
JSON, Protobuf, or plain text. Everything the broker needs to handle a
message properly (like persistence or expiration), and everything a consumer
or on-call engineer needs *without* decoding the payload, lives in the
message's **properties**.

```text
  +---------------------------------------------------+
  | Properties  (message_id, content_type, timestamp, |
  |              delivery_mode, headers={...})        |
  +---------------------------------------------------+
  | Body        (opaque bytes, e.g. UTF-8 JSON)       |
  +---------------------------------------------------+
```

### Standard properties vs. custom headers

AMQP defines a fixed set of standard fields that both RabbitMQ and client
libraries understand directly, plus an open-ended `headers` dictionary for
your own application metadata:

| Field | Purpose |
|---|---|
| `message_id` | Unique ID for this message. Consumers use it to detect duplicates (which *will* happen under at-least-once delivery). |
| `content_type` | MIME type describing how to decode the body (e.g., `application/json`, `application/protobuf`). |
| `timestamp` | Unix timestamp in **whole seconds** when published (`int(time.time())`). Lets consumers measure end-to-end queue lag. |
| `delivery_mode` | `1` = transient (memory only, the default in most clients); `2` = persistent (written to disk in a durable queue). |
| `correlation_id`, `reply_to` | Pairs a request with its response in RPC / request-reply flows. |
| `expiration` | Per-message TTL in milliseconds, passed as a **string** (e.g., `"60000"`). |
| `headers` | Free-form key/value dict for your own fields: `tenant`, schema version, distributed trace IDs, retry counts. |

### Setting properties in Pika

Build a `pika.BasicProperties` instance and pass it to `basic_publish` via
the `properties` keyword argument:

```python
props = pika.BasicProperties(
    message_id="ord-1",
    content_type="application/json",
    timestamp=int(time.time()),
    delivery_mode=pika.DeliveryMode.Persistent,  # or 2
    headers={"tenant": "shop-eu"},
)
channel.basic_publish(exchange="", routing_key="orders", body=payload, properties=props)
```

> [!TIP]
> Properties cost only a few dozen bytes per message and pay for themselves
> the first time you debug a production incident. When a queue backs up at
> 3 a.m., `message_id`, `timestamp`, and `headers` let you answer *"which
> order is this, how old is it, which tenant owns it, and have we seen it
> before?"* directly from the Management UI—without guessing how to decode
> the body.

## Try it

The lab has pre-declared queue `orders`. The starter publishes five JSON
orders with bare bodies and no properties.

Update the loop so every published message includes a `pika.BasicProperties`
object with:

- `message_id`: `ord-<n>` (e.g. `ord-1` through `ord-5`),
- `content_type`: `"application/json"`,
- `timestamp`: current time as whole Unix seconds (`int(time.time())`),
- `headers`: `{"tenant": order["tenant"]}`,
- `delivery_mode`: persistent (`pika.DeliveryMode.Persistent` or `2`).

When you click **Run**, the lab reads all five messages back from `orders`
and verifies every property and header.

