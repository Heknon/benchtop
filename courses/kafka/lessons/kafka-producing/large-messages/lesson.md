---
title: Large messages
summary: Publish documents of up to 3 MB through a topic that takes 1 MB, by storing the bodies aside and producing a reference.
kind: code
stage: failure
minutes: 8
concepts: [message-size]
assumes: [Delivery reports, poll and flush]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#MAX_MESSAGE_BYTES_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#MAX_REQUEST_SIZE_CONFIG
kafka:
  topics:
    - name: documents
      partitions: 3
      config: {max.message.bytes: "1048588"}
runtime:
  timeout: 60
hints:
  - Run the starter and read which documents failed and why. Which sizes are they?
  - "Raising the producer's limit alone moves the refusal from your process to the broker: the topic has its own `max.message.bytes`."
  - The consumer needs enough in the record to find the body later and to know it got the right one.
checks:
  - id: published
    type: records
    title: "Every document has an event on `documents`"
    topic: documents
    sequence: seq
    from: 0
    to: 29
    count: 30
    pass: "`documents` holds all 30 events, seq 0 to 29."
  - id: referenced
    type: records
    title: The large documents travel as references
    topic: documents
    where: {blob: "*"}
    count: 3
    fields: {blob.sha256: "~^[0-9a-f]{64}$", blob.ref: "*"}
    pass: "3 events carry a `blob` reference with a SHA-256 instead of the body."
    hint: Each large document's event needs a `blob` object with `ref`, `sha256` and `size`.
  - id: resolves
    type: compare
    title: Every reference resolves to a stored body
    topic: documents
    where: {blob: "*"}
    field: blob
    sink: true
    pass: "Every `blob` on the topic matches a body stored in the sink, ref, hash and size."
    hint: Store the body (with the same `blob` object) before you produce the reference.
  - id: clean
    type: exit
    title: No delivery failed
    pass: The producer exited 0 with no failed deliveries.
---

A document service publishes an event for each scanned document, with the
scan in the event. It works for months; then a customer uploads a 3 MB scan
and the producer reports:

```text
failed doc-5: MSG_SIZE_TOO_LARGE
```

Kafka is built for many small records. Each layer has a size limit, and all
of them must agree before a big record gets through:

| Where | Setting | Default |
|---|---|---|
| librdkafka producer | `message.max.bytes` | 1000000 |
| Java producer | `max.request.size` | 1048576 |
| broker / topic | `message.max.bytes` / `max.message.bytes` | 1048588 |
| followers | `replica.fetch.max.bytes` | 1048576 |
| consumers | `max.partition.fetch.bytes`, `fetch.max.bytes` | 1 MB, 50 MB |

librdkafka refuses an oversized record in `produce()` itself, with a
`KafkaException`. Raise the client's limit and the broker refuses it instead,
in the delivery report. Raising every limit works for a while, but large
records slow replication, fill the page cache, and make every consumer of the
topic fetch megabytes it may not need.

The usual fix is a **claim check**: store the large body somewhere built for
blobs (an object store), and put a small reference in the event. The
consumer follows the reference when it needs the body.

```python
blob = {"ref": f"blobs/documents/{doc_id}",
        "sha256": hashlib.sha256(body).hexdigest(), "size": len(body)}
store(blob, body)              # first: never publish a dangling reference
producer.produce(TOPIC, key=doc_id, value=json.dumps({"id": doc_id, "blob": blob}))
```

In this lab, `kafkalab.sink(row)` is the object store: store
`{"blob": blob, "data": <base64 body>}`.

## Common traps

- **Measuring the raw body.** The value is what counts: base64 makes a body a
  third larger, and JSON adds the rest of the event.
- **Raising one limit.** A bigger producer limit with the topic at 1 MB only
  moves the error to the broker; a bigger topic limit with followers at 1 MB
  stalls replication.
- **Reference before body.** Produce the reference first and a fast consumer
  finds nothing at the address. Store, then publish.
- **No hash.** Without a hash or size in the event, a consumer cannot tell an
  overwritten or truncated blob from the right one.

## Try it

`documents` takes values up to 1 MB. Make the producer publish an event for
all 30 documents with no failed deliveries: inline bodies for the small ones,
a `blob` reference (`ref`, `sha256`, `size`) for anything over `INLINE_LIMIT`.

### What to look for

The starter lists three failures. Your run should list none, and the panel
should show three events with a `blob` and three stored bodies.
