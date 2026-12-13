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

A document pipeline publishes an event for every scanned invoice, embedding
the scan bytes inside the JSON value. For months every invoice is 10 KB and
everything runs smoothly. Then a customer uploads a 3 MB multi-page scan and
the producer fails immediately:

```text
failed doc-5: MSG_SIZE_TOO_LARGE
```

Kafka is optimized for streams of small records, so **every hop** in the
pipeline enforces a default size limit around 1 MB. A multi-megabyte record
cannot pass unless every layer agrees:

| Where | Setting | Default |
|---|---|---|
| librdkafka producer | `message.max.bytes` | 1,000,000 |
| Java producer | `max.request.size` | 1,048,576 |
| broker / topic | `message.max.bytes` / `max.message.bytes` | 1,048,588 |
| followers | `replica.fetch.max.bytes` | 1,048,576 |
| consumers | `max.partition.fetch.bytes`, `fetch.max.bytes` | 1 MB, 50 MB |

Notice *where* the rejection happens: librdkafka checks `message.max.bytes`
synchronously inside `produce()` and raises a `KafkaException` before queueing
the record. If you raise only the producer limit, the record leaves your
process and the broker rejects it instead, returning `MSG_SIZE_TOO_LARGE` in
`on_delivery`.

You *could* raise all five limits, but multi-megabyte records degrade a cluster
quickly: they evict hot data from the broker's OS page cache, cause spikes in
replication latency, and force every consumer on the topic to download
megabytes even if it only needs the document ID.

The standard pattern for large payloads is a **claim check**: write the large
body to storage built for blobs (like an object store), and publish a small
Kafka event containing a pointer and integrity metadata:

```text
1. Store body  -> [Object store / sink] (holds body)
2. Publish ref -> [Kafka topic] {id, blob:{ref,sha256,size}}
3. Consumer    -> reads small event, fetches body if needed
```

```python
blob = {
    "ref": f"blobs/documents/{doc_id}",
    "sha256": hashlib.sha256(body).hexdigest(),
    "size": len(body),
}
store(blob, body)  # persist body first so the ref is never dangling
producer.produce(
    TOPIC,
    key=doc_id,
    value=json.dumps({"seq": seq, "id": doc_id, "blob": blob}),
)
```

In this lab, `kafkalab.sink(row)` acts as the object store: store
`{"blob": blob, "data": <base64 body>}` before producing the reference event.

> [!IMPORTANT]
> Always store the blob **before** producing the Kafka reference. Consumers
> often read a record within milliseconds of `produce()`; if you publish first
> and write the blob second, fast consumers will hit a missing object.

## Common traps

- **Checking raw `len(body)` instead of the encoded value.** Base64 encoding
  inflates binary bytes by ~33%, and the surrounding JSON keys add more bytes.
  A 780 KB raw scan becomes over 1 MB after base64 and JSON serialization.
- **Raising only the producer limit.** Bumping `message.max.bytes` on the
  producer while the topic stays at 1 MB just shifts the failure from
  `produce()` to the broker's delivery report; raising the topic limit without
  raising `replica.fetch.max.bytes` stalls follower replication.
- **Publishing the reference before storing the body.** If the store write
  fails or lags behind Kafka, consumers receive a dangling pointer they cannot
  resolve.
- **Omitting a hash and size.** Without `sha256` and `size` in the event, a
  consumer cannot detect a truncated upload or a silently overwritten blob.

## Try it

The `documents` topic accepts values up to 1 MB, and `starter.py` defines
`INLINE_LIMIT = 900_000` to leave headroom for keys, headers, and batch
framing. Update the producer so small documents stay inline, while any
serialized event larger than `INLINE_LIMIT` stores its body in
`kafkalab.sink(...)` and publishes a `blob` reference (`ref`, `sha256`,
`size`) instead.

### What to look for

The starter prints three `MSG_SIZE_TOO_LARGE` failures and exits `1`. Your
solution exits `0` with zero failures, all 30 events (`seq` 0 to 29) on
`documents`, three events carrying a `blob` reference, and three matching
bodies stored in the sink.
