---
title: Headers for metadata
summary: Attach a trace id, the source service and the content type to each record as headers, not in the value.
kind: code
stage: options
minutes: 6
concepts: [headers-timestamps]
assumes: [Delivery reports, poll and flush]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/header/internals/RecordHeaders.java
kafka:
  topics:
    - {name: orders, partitions: 3}
runtime:
  timeout: 30
hints:
  - Open a record in the run's panel. Besides key and value, what can a record carry?
  - "`produce()` takes `headers=` as a list of (name, value) pairs or a dict."
  - The trace id must be the one each request arrived with, not one per program run.
checks:
  - id: published
    type: records
    title: "30 orders are on `orders`"
    topic: orders
    count: 30
    format: json
    pass: "`orders` holds the 30 order events as JSON."
  - id: headers
    type: records
    title: Every record carries the three headers
    topic: orders
    headers: [trace-id, source, content-type]
    pass: "All 30 records carry `trace-id`, `source` and `content-type`."
  - id: values
    type: records
    title: The headers hold valid values
    topic: orders
    fields: {"header:trace-id": "~^[0-9a-f]{32}$", "header:source": "checkout", "header:content-type": "application/json"}
    pass: "Every `trace-id` is 32 hex digits, `source` is `checkout` and `content-type` is `application/json`."
    hint: "Expected: `trace-id` as 32 lowercase hex digits, `source: checkout`, `content-type: application/json`."
  - id: per-request
    type: records
    title: Each record has its request's trace id
    topic: orders
    unique: "header:trace-id"
    pass: "The 30 records carry 30 different trace ids, one per request."
---

The checkout service publishes an event for every order. When an order goes
wrong, support wants to follow it from the HTTP request through every
service that touched it, and the consumers want to know who wrote a record
and how its value is encoded before they parse it. None of that is the
order itself.

A record has more than a key and a value: it carries **headers**, an ordered
list of (name, bytes) pairs. They travel with the record, are kept with it in
the log, and reach every consumer and connector, but are not part of the
value, so schemas, compaction keys and payload hashes stay untouched.
Typical headers: a trace id (or W3C `traceparent`), the producing service, a
content type or schema version, a correlation id.

```python
producer.produce(TOPIC, key=order["order"], value=json.dumps(order),
                 headers=[("trace-id", trace_id), ("source", "checkout")])
```

A consumer reads them with `msg.headers()`, a list of (name, bytes) pairs, or
`None` when there are none.

## Common traps

- **Metadata in the value.** Every consumer and schema then has to know about
  it, and a value that is not JSON has nowhere to put it.
- **One trace id per process.** A trace id generated at start-up ties every
  record to one trace; take the id the request came with.
- **Expecting a dict back.** Header names may repeat and keep their order;
  `msg.headers()` is a list, and values come back as bytes.
- **Large headers.** They count towards the record size and are stored with
  every record; keep them short.

## Try it

Publish each order with three headers: `trace-id` (the request's trace id),
`source` (`checkout`) and `content-type` (`application/json`). Leave the value
as it is.

### What to look for

In the run's panel, each record should show the three headers, and no two
records the same trace id.
